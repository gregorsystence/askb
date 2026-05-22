#!/usr/bin/env python3
"""Repair documents_invoices rows: sender from contractor master, recipient from OCR/mandant."""
from __future__ import annotations

import re
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.contractor import Contractor
from app.models.contractor_contact import ContractorContact
from app.models.document_invoice import DocumentInvoice
from app.models.mandant import Mandant
from app.services.email_stage import _extract_invoice_party_fields

ACCOUNTING_MARKERS = (
    "biuro rachunkowe",
    "biuro.gargala",
    "rachunkowe.biuro",
    "fakturownia.pl",
    "noreply@",
)


def _looks_like_accounting_sender(row: DocumentInvoice) -> bool:
    blob = " ".join(
        [
            str(row.sender_name or ""),
            str(row.sender_firstname or ""),
            str(row.sender_email or ""),
        ]
    ).lower()
    return any(marker in blob for marker in ACCOUNTING_MARKERS)


def _resolve_contractor(db, row: DocumentInvoice) -> Contractor | None:
    ref = str(row.sender_reference_id or "").strip()
    if not ref:
        return None
    try:
        ref_uuid = UUID(ref)
    except ValueError:
        return None
    contractor = db.get(Contractor, ref_uuid)
    if contractor and contractor.deleted_at is None:
        return contractor
    contact = db.get(ContractorContact, ref_uuid)
    if contact and contact.deleted_at is None and contact.contractor_id:
        return db.get(Contractor, contact.contractor_id)
    return None


def repair(*, apply: bool = False) -> dict[str, int]:
    stats = {"scanned": 0, "sender_fixed": 0, "recipient_fixed": 0, "reference_fixed": 0}
    with SessionLocal() as db:
        rows = db.execute(
            select(DocumentInvoice).where(
                DocumentInvoice.deleted_at.is_(None),
                DocumentInvoice.sender_type == "subunternehmer",
            )
        ).scalars().all()
        for row in rows:
            stats["scanned"] += 1
            contractor = _resolve_contractor(db, row)
            changed = False

            if contractor is not None:
                ref = str(contractor.id)
                if str(row.sender_reference_id or "") != ref:
                    if apply:
                        row.sender_reference_id = ref
                    stats["reference_fixed"] += 1
                    changed = True
                if _looks_like_accounting_sender(row) or row.sender_company != contractor.contractor_name:
                    if apply:
                        row.sender_name = contractor.contractor_name
                        row.sender_firstname = contractor.contractor_first_name
                        row.sender_company = contractor.contractor_name
                        if contractor.contractor_email and "fakturownia" in str(row.sender_email or "").lower():
                            row.sender_email = contractor.contractor_email
                    stats["sender_fixed"] += 1
                    changed = True

            party = _extract_invoice_party_fields(row.invoices_text_original or row.invoice_text_german)
            from app.services.matchers.invoice_bool import (
                mandant_recipient_db_fields,
                resolve_validated_mandant_recipient,
            )

            mandant = db.get(Mandant, row.mandant_id) if row.mandant_id else None
            validated_mandant, recipient_db, _meta = resolve_validated_mandant_recipient(
                db,
                invoice_text=row.invoices_text_original or row.invoice_text_german or "",
                ocr_party=party,
            )
            if validated_mandant is not None:
                mandant = validated_mandant
                recipient_db = mandant_recipient_db_fields(validated_mandant)
            recipient_wrong = (
                mandant is not None
                and str(row.recipient_company or "").strip() != str(mandant.company_name or "").strip()
            ) or (
                str(row.recipient_name or "").strip().lower() == "bischoff"
                and "bischoff" not in str(row.invoices_text_original or row.invoice_text_german or "").lower()
            )
            if recipient_wrong and mandant is not None and recipient_db:
                if apply:
                    row.mandant_id = mandant.id
                    row.recipient_company = recipient_db.get("recipient_company")
                    row.recipient_street = recipient_db.get("recipient_street")
                    row.recipient_hausnr = recipient_db.get("recipient_hausnr")
                    row.recipient_plz = recipient_db.get("recipient_plz")
                    row.recipient_city = recipient_db.get("recipient_city")
                    row.recipient_country = recipient_db.get("recipient_country")
                    text_low = str(row.invoices_text_original or row.invoice_text_german or "").lower()
                    if row.recipient_name and str(row.recipient_name).lower() not in text_low:
                        row.recipient_name = None
                    if row.recipient_firstname and str(row.recipient_firstname).lower() not in text_low:
                        row.recipient_firstname = None
                    row.mandant_contact_id = None
                stats["recipient_fixed"] += 1
                changed = True
            elif validated_mandant is None and row.mandant_id and apply:
                row.mandant_id = None
                row.recipient_company = party.get("recipient_company")
                row.recipient_street = party.get("recipient_street")
                row.recipient_hausnr = party.get("recipient_hausnr")
                row.recipient_plz = party.get("recipient_plz")
                row.recipient_city = party.get("recipient_city")
                row.recipient_name = None
                row.recipient_firstname = None
                row.mandant_contact_id = None
                stats["recipient_fixed"] += 1
                changed = True
            if changed and not apply:
                print(
                    f"would_fix invoice={row.invoice_nr} id={row.id} "
                    f"sender={row.sender_name}/{row.sender_company} recipient={row.recipient_company}"
                )
        if apply:
            db.commit()
    return stats


def main() -> None:
    apply = "--apply" in sys.argv
    stats = repair(apply=apply)
    mode = "APPLIED" if apply else "DRY-RUN"
    print(f"{mode}: {stats}")


if __name__ == "__main__":
    main()
