"""Validate documents.file_path and backfill missing new_filename values.

Usage:
    PYTHONPATH=/root/askb/backend python scripts/backfill_document_file_paths.py
    PYTHONPATH=/root/askb/backend python scripts/backfill_document_file_paths.py --apply
"""
from __future__ import annotations

import argparse
import json
import sys

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document import Document
from app.services.invoice_file_storage import audit_documents_file_paths, backfill_document_new_filenames


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--limit", type=int, default=5000)
    args = parser.parse_args()

    db = SessionLocal()
    report: dict = {"apply": bool(args.apply), "updated": []}
    try:
        audit = audit_documents_file_paths(db, limit=args.limit)
        report["audit"] = audit
        if args.apply:
            rows = db.execute(
                select(Document).where(Document.deleted_at.is_(None)).limit(args.limit)
            ).scalars().all()
            for row in rows:
                if backfill_document_new_filenames(db, row):
                    report["updated"].append({"document_id": str(row.id), "new_filename": row.new_filename})
            db.commit()
        else:
            db.rollback()
    finally:
        db.close()

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
