"""Recover invoice file_path fields and optionally purge unrecoverable rows + mail.

Usage:
    PYTHONPATH=/root/askb/backend python scripts/invoice_file_recovery.py
    PYTHONPATH=/root/askb/backend python scripts/invoice_file_recovery.py --apply --restore
    PYTHONPATH=/root/askb/backend python scripts/invoice_file_recovery.py --apply --purge-unrecoverable
"""
from __future__ import annotations

import argparse
import json
import sys
from uuid import UUID

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document import Document
from app.models.document_invoice import DocumentInvoice
from app.services.invoice_file_storage import (
    apply_path_fields_from_file,
    audit_invoice_rows,
    backfill_invoice_file_fields,
    delete_invoice,
    find_orphan_file_by_hash,
    resolve_invoice_file,
    restore_invoice_row,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Persist changes (default dry-run).")
    parser.add_argument("--restore", action="store_true", help="Restore soft-deleted rows when file exists.")
    parser.add_argument("--purge-unrecoverable", action="store_true", help="Soft-delete invoices+mails that stay broken.")
    parser.add_argument("--include-deleted", action="store_true")
    args = parser.parse_args()

    db = SessionLocal()
    report = {
        "apply": bool(args.apply),
        "restore": bool(args.restore),
        "purge_unrecoverable": bool(args.purge_unrecoverable),
        "reconstructed": [],
        "restored": [],
        "still_missing": [],
        "purged": [],
    }
    try:
        stmt = select(DocumentInvoice).order_by(DocumentInvoice.created_at.desc())
        if not args.include_deleted:
            stmt = stmt.where(DocumentInvoice.deleted_at.is_(None))
        rows = db.execute(stmt).scalars().all()

        for row in rows:
            doc = db.get(Document, row.document_id) if row.document_id else None
            before = resolve_invoice_file(db, row, document=doc)
            result = backfill_invoice_file_fields(db, row, document=doc)
            after = resolve_invoice_file(db, row, document=doc)

            if not after.exists and row.content_hash:
                orphan = find_orphan_file_by_hash(str(row.content_hash))
                if orphan and orphan.is_file():
                    changed = apply_path_fields_from_file(row, orphan, document=doc)
                    result = {"status": "updated_from_orphan", "changed_fields": changed, "path": str(orphan)}
                    after = resolve_invoice_file(db, row, document=doc)

            if args.apply and result.get("changed_fields"):
                db.commit()
                db.refresh(row)

            if after.exists:
                entry = {
                    "invoice_id": str(row.id),
                    "invoice_nr": row.invoice_nr,
                    "path": str(after.path),
                    "changed_fields": result.get("changed_fields") or [],
                    "was_deleted": bool(row.deleted_at),
                }
                if row.deleted_at and args.restore:
                    if args.apply:
                        restore_invoice_row(db, row)
                        db.commit()
                        db.refresh(row)
                    entry["restored"] = True
                    report["restored"].append(entry)
                else:
                    report["reconstructed"].append(entry)
                continue

            missing_entry = {
                "invoice_id": str(row.id),
                "invoice_nr": row.invoice_nr,
                "status_before": before.source,
                "document_id": str(row.document_id) if row.document_id else None,
            }
            report["still_missing"].append(missing_entry)

            if args.purge_unrecoverable and args.apply:
                _, purge_result = delete_invoice(db, invoice_id=row.id, mode="full")
                report["purged"].append(purge_result)

        if args.apply:
            db.commit()
        else:
            db.rollback()

        audit = audit_invoice_rows(db, include_deleted=args.include_deleted)
        report["post_audit_summary"] = audit.get("summary")
    finally:
        db.close()

    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(
        f"\nSummary: reconstructed={len(report['reconstructed'])} restored={len(report['restored'])} "
        f"still_missing={len(report['still_missing'])} purged={len(report['purged'])} apply={report['apply']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
