"""Backfill documents_invoices.file_path and filename fields from documents or disk.

Usage:
    PYTHONPATH=/root/askb/backend python scripts/backfill_invoice_file_paths.py
    PYTHONPATH=/root/askb/backend python scripts/backfill_invoice_file_paths.py --apply
"""
from __future__ import annotations

import argparse
import json
import sys

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document import Document
from app.models.document_invoice import DocumentInvoice
from app.services.invoice_file_storage import backfill_invoice_file_fields


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--limit", type=int, default=5000)
    args = parser.parse_args()

    db = SessionLocal()
    report = {"apply": bool(args.apply), "updated": [], "already_ok": [], "missing_file": []}
    try:
        rows = db.execute(
            select(DocumentInvoice)
            .where(DocumentInvoice.deleted_at.is_(None))
            .order_by(DocumentInvoice.created_at.desc())
            .limit(args.limit)
        ).scalars().all()
        for row in rows:
            doc = db.get(Document, row.document_id) if row.document_id else None
            result = backfill_invoice_file_fields(db, row, document=doc)
            entry = {"invoice_id": str(row.id), "invoice_nr": row.invoice_nr, **result}
            status = result.get("status") or "unknown"
            if status in {"updated", "updated_from_document"}:
                report["updated"].append(entry)
                if args.apply:
                    db.commit()
                    db.refresh(row)
            elif status == "already_ok":
                report["already_ok"].append(entry)
            else:
                report["missing_file"].append(entry)
        if not args.apply:
            db.rollback()
        report["summary"] = {
            "scanned": len(rows),
            "updated": len(report["updated"]),
            "already_ok": len(report["already_ok"]),
            "missing_file": len(report["missing_file"]),
        }
    finally:
        db.close()

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
