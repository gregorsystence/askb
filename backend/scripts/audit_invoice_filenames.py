#!/usr/bin/env python3
"""Readonly audit: stored vs original filename on invoices."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document_invoice import DocumentInvoice


def main() -> None:
    with SessionLocal() as db:
        rows = db.execute(
            select(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None))
        ).scalars().all()
        missing_new = 0
        same_as_original = 0
        for row in rows:
            if not row.new_filename:
                missing_new += 1
                print("missing_new_filename", row.invoice_nr, row.original_filename)
            elif row.original_filename and row.new_filename == row.original_filename:
                same_as_original += 1
        print(f"scanned={len(rows)} missing_new_filename={missing_new} new_equals_original={same_as_original}")


if __name__ == "__main__":
    main()
