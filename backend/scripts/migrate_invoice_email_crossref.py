"""Migrate invoice email cross-references, recover files, purge unrecoverable rows.

Usage:
    PYTHONPATH=/root/askb/backend python scripts/migrate_invoice_email_crossref.py
    PYTHONPATH=/root/askb/backend python scripts/migrate_invoice_email_crossref.py --apply
    PYTHONPATH=/root/askb/backend python scripts/migrate_invoice_email_crossref.py --apply --purge-unrecoverable
    PYTHONPATH=/root/askb/backend python scripts/migrate_invoice_email_crossref.py --apply --orphan-cleanup
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document import Document
from app.models.document_invoice import DocumentInvoice
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services import email_stage
from app.services.invoice_file_storage import (
    apply_email_crossref_from_links,
    apply_path_fields_from_file,
    backfill_invoice_file_fields,
    cleanup_rechnungseingang_orphans,
    clear_zombie_source_stage_item_ids,
    delete_invoice,
    find_orphan_file_by_hash,
    resolve_invoice_file,
    verify_rechnungsliste_gates,
)


def _report_path() -> Path:
    ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    root = Path(__file__).resolve().parent / "reports"
    root.mkdir(parents=True, exist_ok=True)
    return root / f"migrate_v2_{ts}.json"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Persist changes (default dry-run).")
    parser.add_argument("--purge-unrecoverable", action="store_true", help="Full-delete invoices still missing files.")
    parser.add_argument("--orphan-cleanup", action="store_true", help="Delete rechnungseingang/ orphans without DB ref.")
    parser.add_argument("--include-deleted", action="store_true")
    args = parser.parse_args()

    db = SessionLocal()
    report: dict = {
        "generated_at": datetime.now(UTC).isoformat(),
        "apply": bool(args.apply),
        "purge_unrecoverable": bool(args.purge_unrecoverable),
        "orphan_cleanup": bool(args.orphan_cleanup),
        "recovered": [],
        "mail_linked": [],
        "no_mail_link": [],
        "purged": [],
        "zombie_stage_cleared": {},
        "orphan_cleanup_result": None,
        "verify_gates": None,
    }
    try:
        stmt = select(DocumentInvoice).order_by(DocumentInvoice.created_at.desc())
        if not args.include_deleted:
            stmt = stmt.where(DocumentInvoice.deleted_at.is_(None))
        rows = db.execute(stmt).scalars().all()

        for row in rows:
            doc = db.get(Document, row.document_id) if row.document_id else None
            result = backfill_invoice_file_fields(db, row, document=doc)
            after = resolve_invoice_file(db, row, document=doc)

            if not after.exists and row.content_hash:
                orphan = find_orphan_file_by_hash(str(row.content_hash))
                if orphan and orphan.is_file():
                    changed = apply_path_fields_from_file(row, orphan, document=doc)
                    result = {"status": "updated_from_orphan", "changed_fields": changed, "path": str(orphan)}
                    after = resolve_invoice_file(db, row, document=doc)

            if after.exists:
                report["recovered"].append(
                    {
                        "invoice_id": str(row.id),
                        "invoice_nr": row.invoice_nr,
                        "path": str(after.path),
                        "recovery_status": result.get("status"),
                    }
                )
            elif args.purge_unrecoverable and args.apply and row.deleted_at is None:
                _, purge_meta = delete_invoice(db, invoice_id=row.id, mode="full")
                report["purged"].append(purge_meta)
                continue

            crossref = apply_email_crossref_from_links(db, row)
            if crossref.get("status") == "no_mail_link" and row.source_stage_item_id:
                stage_item = db.get(MailStageItem, row.source_stage_item_id)
                if stage_item is not None:
                    stage_attachments = db.execute(
                        select(MailStageAttachment).where(
                            MailStageAttachment.mail_stage_item_id == stage_item.id,
                            MailStageAttachment.deleted_at.is_(None),
                        )
                    ).scalars().all()
                    email_row = email_stage._upsert_documents_email_projection(
                        db,
                        item=stage_item,
                        attachments=stage_attachments,
                    )
                    if args.apply:
                        db.commit()
                    crossref = apply_email_crossref_from_links(db, row)
                    crossref["recovered_from_stage_item"] = str(stage_item.id)
                    crossref["email_projection_id"] = str(email_row.id)
            if crossref.get("status") == "no_mail_link":
                report["no_mail_link"].append(
                    {
                        "invoice_id": str(row.id),
                        "invoice_nr": row.invoice_nr,
                        "file_exists": after.exists,
                    }
                )
            else:
                report["mail_linked"].append(
                    {
                        "invoice_id": str(row.id),
                        "invoice_nr": row.invoice_nr,
                        "crossref_status": crossref.get("status"),
                        "changed_fields": crossref.get("changed_fields") or [],
                        "email_id": crossref.get("email_id"),
                    }
                )

            if args.apply:
                db.commit()
                db.refresh(row)

        zombie_result = clear_zombie_source_stage_item_ids(db)
        report["zombie_stage_cleared"] = zombie_result
        if args.apply and zombie_result.get("cleared_count", 0) > 0:
            db.commit()

        if args.orphan_cleanup:
            orphan_result = cleanup_rechnungseingang_orphans(db, apply=bool(args.apply))
            report["orphan_cleanup_result"] = orphan_result
            if args.apply:
                db.commit()

        if args.apply:
            db.commit()
        else:
            db.rollback()

        report["verify_gates"] = verify_rechnungsliste_gates(db)
    finally:
        db.close()

    out_path = _report_path()
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(
        f"\nSummary: recovered={len(report['recovered'])} mail_linked={len(report['mail_linked'])} "
        f"no_mail_link={len(report['no_mail_link'])} purged={len(report['purged'])} "
        f"zombie_cleared={report['zombie_stage_cleared'].get('cleared_count', 0)} apply={report['apply']}"
    )
    print(f"Report written to {out_path}")
    gates = report.get("verify_gates") or {}
    return 0 if gates.get("all_gates_pass") else 1


if __name__ == "__main__":
    sys.exit(main())
