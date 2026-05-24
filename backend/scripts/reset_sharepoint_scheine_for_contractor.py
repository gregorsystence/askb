#!/usr/bin/env python3
"""Soft-delete all SharePoint-imported Scheine for one contractor (re-import policy).

Usage:
    .venv/bin/python scripts/reset_sharepoint_scheine_for_contractor.py --contractor-id <uuid>
    .venv/bin/python scripts/reset_sharepoint_scheine_for_contractor.py --contractor-id <uuid> --apply
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import or_, select

from app.core.db import SessionLocal
from app.models.document import Document, DocumentType


def reset_sharepoint_scheine_for_contractor(db, *, contractor_id: UUID, apply: bool) -> dict:
    now = datetime.now(UTC)
    rows = db.execute(
        select(Document)
        .join(DocumentType, DocumentType.id == Document.document_type_id)
        .where(
            Document.deleted_at.is_(None),
            Document.owner_kind == "contractor",
            Document.owner_id == contractor_id,
            Document.import_item_id.is_not(None),
            or_(
                DocumentType.storage_data_table.in_(["documents_suscheine", "documents"]),
                (DocumentType.storage_data_table.is_(None)) & (DocumentType.storage_target_table.in_(["documents_suscheine", "documents"])),
            ),
        )
    ).scalars().all()

    meta = {
        "contractor_id": str(contractor_id),
        "documents_found": len(rows),
        "document_ids": [str(r.id) for r in rows],
        "filenames": [r.original_filename for r in rows],
        "applied": False,
    }
    if not apply:
        return meta

    for row in rows:
        row.deleted_at = now
    meta["applied"] = True
    return meta


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--contractor-id", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    contractor_id = UUID(str(args.contractor_id))
    db = SessionLocal()
    try:
        report = reset_sharepoint_scheine_for_contractor(db, contractor_id=contractor_id, apply=bool(args.apply))
        if args.apply:
            db.commit()
        else:
            db.rollback()
    finally:
        db.close()

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
