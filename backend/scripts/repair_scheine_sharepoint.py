"""Repair missing SharePoint copies for committed Scheine documents.

Usage:
    PYTHONPATH=/root/askb/backend python3 scripts/repair_scheine_sharepoint.py
    PYTHONPATH=/root/askb/backend python3 scripts/repair_scheine_sharepoint.py --apply
    PYTHONPATH=/root/askb/backend python3 scripts/repair_scheine_sharepoint.py --apply --limit 200
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import or_, select

from app.core.db import SessionLocal
from app.models._base import OwnerKind
from app.models.contractor import Contractor
from app.models.document import Document, DocumentType
from app.services import document_file_resolver as file_resolver
from app.services.contractor_sharepoint_folders import upload_scheine_document_to_sharepoint


def _needs_sharepoint_repair(row: Document) -> bool:
    status = str(row.sharepoint_copy_status or "").strip().lower()
    item_id = str(row.sharepoint_item_id or "").strip()
    return status != "done" or not item_id


def repair_scheine_sharepoint_batch(*, apply: bool, limit: int) -> dict:
    db = SessionLocal()
    processed = 0
    uploaded = 0
    skipped = 0
    failed = 0
    details: list[dict] = []
    try:
        stmt = (
            select(Document, DocumentType, Contractor)
            .join(DocumentType, DocumentType.id == Document.document_type_id)
            .outerjoin(Contractor, Contractor.id == Document.owner_id)
            .where(
                Document.deleted_at.is_(None),
                DocumentType.deleted_at.is_(None),
                Document.owner_kind == OwnerKind.contractor.value,
                or_(
                    DocumentType.storage_data_table.in_(["documents_suscheine", "documents"]),
                    (DocumentType.storage_data_table.is_(None))
                    & (DocumentType.storage_target_table.in_(["documents_suscheine", "documents"])),
                ),
            )
            .order_by(Document.created_at.desc())
            .limit(limit)
        )
        rows = db.execute(stmt).all()
        for document, document_type, contractor in rows:
            if not _needs_sharepoint_repair(document):
                continue
            processed += 1
            resolved = file_resolver.resolve_document_file(document, db=db)
            entry = {
                "document_id": str(document.id),
                "document_type": document_type.code,
                "owner_id": str(document.owner_id) if document.owner_id else None,
                "file_exists": resolved.exists,
                "sharepoint_copy_status": document.sharepoint_copy_status,
            }
            if contractor is None or contractor.deleted_at is not None:
                skipped += 1
                entry["status"] = "skipped_no_contractor"
                details.append(entry)
                continue
            if not resolved.exists:
                skipped += 1
                entry["status"] = "skipped_missing_file"
                details.append(entry)
                continue
            if not apply:
                entry["status"] = "would_upload"
                details.append(entry)
                continue
            try:
                ok = upload_scheine_document_to_sharepoint(
                    db,
                    document=document,
                    contractor=contractor,
                    document_type=document_type,
                )
                db.commit()
                db.refresh(document)
                if ok:
                    uploaded += 1
                    entry["status"] = "uploaded"
                    entry["sharepoint_item_id"] = document.sharepoint_item_id
                else:
                    failed += 1
                    entry["status"] = "failed"
                    entry["error"] = document.sharepoint_copy_last_error
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                failed += 1
                entry["status"] = "failed"
                entry["error"] = str(exc)[:600]
            details.append(entry)
    finally:
        db.close()
    return {
        "apply": apply,
        "limit": limit,
        "processed": processed,
        "uploaded": uploaded,
        "skipped": skipped,
        "failed": failed,
        "details": details,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--limit", type=int, default=500)
    args = parser.parse_args()
    report = repair_scheine_sharepoint_batch(apply=args.apply, limit=args.limit)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
