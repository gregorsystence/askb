#!/usr/bin/env python3
"""Readonly audit: mandant coverage on documents_invoices."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.models.document_invoice import DocumentInvoice


def main() -> None:
    with SessionLocal() as db:
        total = db.scalar(
            select(func.count()).select_from(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None))
        )
        no_m = db.scalar(
            select(func.count())
            .select_from(DocumentInvoice)
            .where(DocumentInvoice.deleted_at.is_(None), DocumentInvoice.mandant_id.is_(None))
        )
        print(f"total={total} no_mandant={no_m} pct={100 * no_m / total:.1f}%")
        samples = db.execute(
            select(DocumentInvoice.invoice_nr, DocumentInvoice.sender_type, DocumentInvoice.recipient_company)
            .where(DocumentInvoice.deleted_at.is_(None), DocumentInvoice.mandant_id.is_(None))
            .limit(15)
        ).all()
        for s in samples:
            print(" ", s)


if __name__ == "__main__":
    main()
