"""Audit script: find IASP-related records already committed to target tables.

Searches documents_invoices, documents_projects, and documents_emails for
records that reference IASP (by mandant_id, company name, subject, or text).

Usage:
    cd backend
    .venv/bin/python scripts/audit_iasp_committed_documents.py           # report only
    .venv/bin/python scripts/audit_iasp_committed_documents.py --apply   # nullify mandant_id (Phase 2)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import or_, select
from app.core.db import SessionLocal
from app.models.document_invoice import DocumentInvoice
from app.models.document_project import DocumentProject
from app.models.documents_email import DocumentsEmail

IASP_MANDANT_UUID = "15892c45-3e64-4cc5-8f02-fb459892eccb"
IASP_TOKENS = ("iasp", "6161578948", "iasp spółka", "iasp sp. z")


def _text_match(col):
    return [col.ilike(f"%{tok}%") for tok in IASP_TOKENS]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="Nullify IASP mandant_id on found records (Phase 2)")
    args = parser.parse_args()

    with SessionLocal() as db:
        print("=" * 72)
        print("IASP Committed Documents Audit")
        print("=" * 72)

        invoice_rows = db.execute(
            select(DocumentInvoice).where(
                DocumentInvoice.deleted_at.is_(None),
                or_(
                    DocumentInvoice.mandant_id == IASP_MANDANT_UUID,
                    *_text_match(DocumentInvoice.recipient_company),
                ),
            )
        ).scalars().all()

        print(f"\n[documents_invoices] Found {len(invoice_rows)} IASP-related record(s):")
        for r in invoice_rows:
            action = "nullify_mandant" if str(r.mandant_id) == IASP_MANDANT_UUID else "review_company"
            print(f"  id={r.id}  mandant={r.mandant_id}  company={r.recipient_company!r}  "
                  f"invoice_number={getattr(r, 'invoice_number', '?')}  -> {action}")
            if args.apply and str(r.mandant_id) == IASP_MANDANT_UUID:
                r.mandant_id = None

        project_rows = db.execute(
            select(DocumentProject).where(
                DocumentProject.deleted_at.is_(None),
                DocumentProject.mandant_id == IASP_MANDANT_UUID,
            )
        ).scalars().all()

        print(f"\n[documents_projects] Found {len(project_rows)} IASP-related record(s):")
        for r in project_rows:
            print(f"  id={r.id}  mandant={r.mandant_id}  table={r.storage_data_table}")
            if args.apply:
                r.mandant_id = None

        email_rows = db.execute(
            select(DocumentsEmail).where(
                DocumentsEmail.deleted_at.is_(None),
                or_(
                    DocumentsEmail.mandant_id == IASP_MANDANT_UUID,
                    *_text_match(DocumentsEmail.subject),
                ),
            )
        ).scalars().all()

        print(f"\n[documents_emails] Found {len(email_rows)} IASP-related record(s):")
        for r in email_rows:
            action = "nullify_mandant" if str(r.mandant_id) == IASP_MANDANT_UUID else "review_subject"
            print(f"  id={r.id}  mandant={r.mandant_id}  subject={r.subject!r}  -> {action}")
            if args.apply and str(r.mandant_id) == IASP_MANDANT_UUID:
                r.mandant_id = None

        total = len(invoice_rows) + len(project_rows) + len(email_rows)
        print(f"\nTotal IASP-related records: {total}")

        if args.apply:
            db.commit()
            print("\n[APPLIED] mandant_id nullified for records referencing IASP mandant UUID.")
        else:
            print("\n[DRY-RUN] No changes applied. Re-run with --apply to fix.")


if __name__ == "__main__":
    main()
