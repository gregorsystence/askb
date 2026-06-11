"""Create/update IASP mandant + contractor entries and link invoice/email projections."""
from __future__ import annotations

import re
import sys
from pathlib import Path

from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal  # noqa: E402
from app.models.contractor import Contractor  # noqa: E402
from app.models.document_invoice import DocumentInvoice  # noqa: E402
from app.models.documents_email import DocumentsEmail  # noqa: E402
from app.models.mandant import Mandant  # noqa: E402

IASP_NAME = "IASP SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ"


def normalize_name(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", value.strip().lower())
    return cleaned.strip("_")


def main() -> None:
    db = SessionLocal()
    try:
        soft_deleted_iasp = db.execute(
            select(Mandant)
            .where(Mandant.deleted_at.isnot(None), Mandant.company_name.ilike("%IASP%"))
            .limit(1)
        ).scalar_one_or_none()
        if soft_deleted_iasp is not None:
            print(
                f"IASP mandant already exists but is soft-deleted (id={soft_deleted_iasp.id}, "
                f"deleted_at={soft_deleted_iasp.deleted_at}). Skipping creation to respect exclusion."
            )
            db.close()
            return

        mandant = db.execute(
            select(Mandant)
            .where(Mandant.deleted_at.is_(None), Mandant.company_name.ilike("%IASP%"))
            .order_by(Mandant.updated_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if mandant is None:
            mandant = Mandant(
                company_name=IASP_NAME,
                company_name_normalized=normalize_name(IASP_NAME),
                street="ul. Lwowska",
                house_number="12/10",
                postal_code="59-620",
                city="Gryfów Śląski",
                country="Polen",
                notes="bootstrap_script=bootstrap_iasp_entities",
                status="active",
            )
            db.add(mandant)
            db.flush()
        else:
            mandant.street = mandant.street or "ul. Lwowska"
            mandant.house_number = mandant.house_number or "12/10"
            mandant.postal_code = mandant.postal_code or "59-620"
            mandant.city = mandant.city or "Gryfów Śląski"
            mandant.country = mandant.country or "Polen"

        contractor = db.execute(
            select(Contractor)
            .where(Contractor.deleted_at.is_(None), Contractor.contractor_name.ilike("%IASP%"))
            .order_by(Contractor.updated_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if contractor is None:
            contractor = Contractor(
                contractor_name=IASP_NAME,
                contractor_name_normalized=normalize_name(IASP_NAME),
                contractor_street="ul. Lwowska",
                contractor_house_number="12/10",
                contractor_postal_code="59-620",
                contractor_city="Gryfów Śląski",
                contractor_country="Polen",
                contractor_tax_id_pl_nip="6161578948",
                contractor_active=True,
                contractor_notes="bootstrap_script=bootstrap_iasp_entities",
            )
            db.add(contractor)
            db.flush()

        updated_invoices = 0
        invoice_rows = db.execute(
            select(DocumentInvoice).where(
                DocumentInvoice.deleted_at.is_(None),
                DocumentInvoice.mandant_id.is_(None),
                DocumentInvoice.recipient_company.ilike("%IASP%"),
            )
        ).scalars().all()
        for row in invoice_rows:
            row.mandant_id = mandant.id
            updated_invoices += 1

        updated_emails = 0
        email_rows = db.execute(
            select(DocumentsEmail).where(
                DocumentsEmail.deleted_at.is_(None),
                DocumentsEmail.mandant_id.is_(None),
                DocumentsEmail.subject.ilike("%IASP%"),
            )
        ).scalars().all()
        for row in email_rows:
            row.mandant_id = mandant.id
            updated_emails += 1

        db.commit()
        print(f"Mandant ready: {mandant.id}")
        print(f"Contractor ready: {contractor.id}")
        print(f"Linked rows - invoices: {updated_invoices}, emails: {updated_emails}")
    finally:
        db.close()


if __name__ == "__main__":
    main()

