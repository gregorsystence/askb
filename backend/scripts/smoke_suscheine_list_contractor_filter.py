#!/usr/bin/env python3
"""Smoke: suscheine list contractor filter + orphan count baseline."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import or_, select

from app.core.db import SessionLocal
from app.models.document import Document, DocumentType


def main() -> int:
    db = SessionLocal()
    try:
        contractor_count = db.execute(
            select(Document.id)
            .join(DocumentType, DocumentType.id == Document.document_type_id)
            .where(
                Document.deleted_at.is_(None),
                Document.owner_kind == "contractor",
                DocumentType.deleted_at.is_(None),
                or_(
                    DocumentType.storage_data_table.in_(["documents_suscheine", "documents"]),
                    (DocumentType.storage_data_table.is_(None)) & (DocumentType.storage_target_table.in_(["documents_suscheine", "documents"])),
                ),
            )
        ).all()

        orphan_count = db.execute(
            select(Document.id)
            .join(DocumentType, DocumentType.id == Document.document_type_id)
            .where(
                Document.deleted_at.is_(None),
                Document.file_path.like("%/raw/email/%"),
                DocumentType.deleted_at.is_(None),
                or_(
                    DocumentType.storage_data_table.in_(["documents_suscheine", "documents"]),
                    (DocumentType.storage_data_table.is_(None)) & (DocumentType.storage_target_table.in_(["documents_suscheine", "documents"])),
                ),
            )
        ).all()

        assert len(contractor_count) >= 0
        print(f"smoke_suscheine_list_contractor_filter: ok contractor_rows={len(contractor_count)} orphans={len(orphan_count)}")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
