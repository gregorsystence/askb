#!/usr/bin/env python3
"""Move IFT GmbH from suppliers to customers and relink entity references."""
from __future__ import annotations

import re
import sys
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import or_, select

from app.core.db import SessionLocal
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.models.document_invoice import DocumentInvoice
from app.models.documents_email import DocumentsEmail, DocumentsEmailMatch
from app.models.entity_email_match_pattern import EntityEmailMatchPattern
from app.models.mail_stage import MailStageItem
from app.models.supplier import Supplier
from app.models.supplier_contact import SupplierContact
from app.models._base import EntityStatus


SUPPLIER_ID = UUID("0c1672f0-fca9-4334-84d3-fcbaf1f62778")
IFT_DOMAIN = "ift-gmbh.net"


def _normalize_company_name(value: str) -> str:
    s = unicodedata.normalize("NFKD", value or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-zA-Z0-9]+", "_", s.strip().lower())
    return s.strip("_")


def _split_person_name(value: str | None) -> tuple[str | None, str]:
    text = re.sub(r"\s+", " ", str(value or "").strip())
    if not text:
        return None, "Unbekannt"
    if "@" in text and " " not in text:
        local = text.split("@", 1)[0]
        return None, local[:255] or "Unbekannt"
    parts = [p for p in text.split(" ") if p]
    if len(parts) == 1:
        return None, parts[0][:255]
    return " ".join(parts[:-1])[:255], parts[-1][:255]


def _ensure_customer_contact(
    db,
    *,
    customer_id: UUID,
    first_name: str | None,
    last_name: str,
    email: str | None,
    phone: str | None = None,
    notes: str | None = None,
) -> CustomerContact:
    email_norm = str(email or "").strip().lower() or None
    stmt = select(CustomerContact).where(
        CustomerContact.customer_id == customer_id,
        CustomerContact.deleted_at.is_(None),
    )
    if email_norm:
        stmt = stmt.where(CustomerContact.email == email_norm)
    else:
        stmt = stmt.where(
            CustomerContact.last_name == last_name,
            CustomerContact.first_name == first_name,
        )
    existing = db.execute(stmt.limit(1)).scalar_one_or_none()
    if existing is not None:
        return existing
    row = CustomerContact(
        customer_id=customer_id,
        first_name=first_name,
        last_name=last_name,
        email=email_norm,
        phone=phone,
        notes=notes,
        active=True,
    )
    db.add(row)
    db.flush()
    return row


def main() -> int:
    db = SessionLocal()
    try:
        supplier = db.get(Supplier, SUPPLIER_ID)
        if supplier is None or supplier.deleted_at is not None:
            print("supplier_not_found_or_deleted")
            return 1

        company_name = (supplier.company or supplier.name or "IFT GmbH").strip()
        normalized = _normalize_company_name(company_name)[:255]
        customer = db.execute(
            select(Customer).where(
                Customer.deleted_at.is_(None),
                or_(
                    Customer.company_name_normalized == normalized,
                    Customer.company_name.ilike("%IFT%"),
                ),
            )
        ).scalar_one_or_none()

        if customer is None:
            customer = Customer(
                company_name=company_name[:255],
                company_name_normalized=normalized,
                street=supplier.street,
                house_number=supplier.house_number,
                postal_code=supplier.postal_code,
                city=supplier.city,
                country=(supplier.country or "Deutschland")[:128],
                customer_email=(supplier.email or "").strip().lower() or None,
                customer_phone=supplier.phone or supplier.mobile_phone,
                customer_domain=IFT_DOMAIN,
                status=EntityStatus.active.value,
                notes=(supplier.notes or "Migriert von suppliers (IFT GmbH).")[:10000],
            )
            db.add(customer)
            db.flush()
            print(f"created_customer={customer.id}")
        else:
            print(f"reuse_customer={customer.id}")
            if not customer.customer_email and supplier.email:
                customer.customer_email = supplier.email.strip().lower()
            if not customer.customer_domain:
                customer.customer_domain = IFT_DOMAIN
            if not customer.street and supplier.street:
                customer.street = supplier.street
            if not customer.house_number and supplier.house_number:
                customer.house_number = supplier.house_number
            if not customer.postal_code and supplier.postal_code:
                customer.postal_code = supplier.postal_code
            if not customer.city and supplier.city:
                customer.city = supplier.city

        supplier_contacts = db.execute(
            select(SupplierContact).where(
                SupplierContact.supplier_id == supplier.id,
                SupplierContact.deleted_at.is_(None),
            )
        ).scalars().all()
        migrated_contacts = 0
        for contact in supplier_contacts:
            _ensure_customer_contact(
                db,
                customer_id=customer.id,
                first_name=contact.first_name,
                last_name=contact.last_name,
                email=contact.email,
                phone=contact.phone,
                notes=contact.notes,
            )
            contact.deleted_at = datetime.now(UTC)
            migrated_contacts += 1

        stage_rows = db.execute(
            select(MailStageItem).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.prematch_entity_id == str(supplier.id),
            )
        ).scalars().all()
        stage_contacts = 0
        for row in stage_rows:
            first_name, last_name = _split_person_name(row.sender_name or row.prematch_label)
            if row.sender_email:
                _ensure_customer_contact(
                    db,
                    customer_id=customer.id,
                    first_name=first_name,
                    last_name=last_name,
                    email=row.sender_email,
                    notes="Aus mail_stage_items übernommen",
                )
                stage_contacts += 1
            row.entity_kind = "kunde"
            row.prematch_entity_id = str(customer.id)
            row.prematch_label = company_name[:255]

        email_matches = db.execute(
            select(DocumentsEmailMatch).where(
                DocumentsEmailMatch.deleted_at.is_(None),
                DocumentsEmailMatch.entity_type == "lieferant",
                DocumentsEmailMatch.entity_id == str(supplier.id),
            )
        ).scalars().all()
        for match in email_matches:
            match.entity_type = "kunde"
            match.entity_id = str(customer.id)
            email = db.get(DocumentsEmail, match.email_id)
            if email and email.deleted_at is None:
                email.entity_kind = "kunde"

        emails_ift = db.execute(
            select(DocumentsEmail).where(
                DocumentsEmail.deleted_at.is_(None),
                DocumentsEmail.entity_kind == "lieferant",
                or_(
                    DocumentsEmail.sender_email.ilike(f"%@{IFT_DOMAIN}"),
                    DocumentsEmail.sender_email.ilike(f"%@scan.{IFT_DOMAIN}"),
                    DocumentsEmail.sender_name.ilike("%IFT%"),
                ),
            )
        ).scalars().all()
        for email in emails_ift:
            email.entity_kind = "kunde"

        invoice_rows = db.execute(
            select(DocumentInvoice).where(
                DocumentInvoice.deleted_at.is_(None),
                or_(
                    DocumentInvoice.sender_reference_id == str(supplier.id),
                    DocumentInvoice.sender_company.ilike("%IFT%"),
                    DocumentInvoice.sender_email.ilike(f"%@{IFT_DOMAIN}"),
                    DocumentInvoice.sender_name.ilike("%IFT%"),
                ),
            )
        ).scalars().all()
        for invoice in invoice_rows:
            invoice.sender_reference_id = str(customer.id)
            if (invoice.sender_type or "").strip().lower() == "lieferant":
                invoice.sender_type = "kunde"

        patterns = db.execute(
            select(EntityEmailMatchPattern).where(
                EntityEmailMatchPattern.deleted_at.is_(None),
                EntityEmailMatchPattern.entity_kind == "lieferant",
                EntityEmailMatchPattern.entity_id == supplier.id,
            )
        ).scalars().all()
        for pattern in patterns:
            pattern.entity_kind = "kunde"
            pattern.entity_id = customer.id

        existing_domain_pattern = db.execute(
            select(EntityEmailMatchPattern).where(
                EntityEmailMatchPattern.deleted_at.is_(None),
                EntityEmailMatchPattern.entity_kind == "kunde",
                EntityEmailMatchPattern.entity_id == customer.id,
                EntityEmailMatchPattern.pattern == IFT_DOMAIN,
            )
        ).scalar_one_or_none()
        if existing_domain_pattern is None:
            db.add(
                EntityEmailMatchPattern(
                    entity_kind="kunde",
                    entity_id=customer.id,
                    pattern=IFT_DOMAIN,
                    match_mode="domain_suffix",
                    priority=50,
                    reason_code="identity_email_pattern_match",
                    active=True,
                    notes="IFT GmbH domain nach Migration von Lieferant",
                )
            )

        supplier.deleted_at = datetime.now(UTC)
        db.commit()

        print(
            {
                "customer_id": str(customer.id),
                "supplier_id": str(supplier.id),
                "supplier_contacts_migrated": migrated_contacts,
                "stage_items_updated": len(stage_rows),
                "stage_contacts_ensured": stage_contacts,
                "email_matches_updated": len(email_matches),
                "documents_emails_updated": len(emails_ift),
                "documents_invoices_updated": len(invoice_rows),
                "patterns_updated": len(patterns),
                "supplier_soft_deleted": True,
            }
        )
        return 0
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
