#!/usr/bin/env python3
"""Clear valid_until on Gewerbeanmeldung (trade_registration) and ensure has_expiry=false.

Usage:
  PYTHONPATH=/root/askb/backend python scripts/clear_gewerbeanmeldung_valid_until.py
  PYTHONPATH=/root/askb/backend python scripts/clear_gewerbeanmeldung_valid_until.py --apply
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select, update

from app.core.db import SessionLocal
from app.models.document import Document, DocumentType


def run(*, apply: bool = False) -> dict:
    stats = {"type_rows": 0, "docs_with_valid_until": 0, "docs_cleared": 0, "samples": []}
    with SessionLocal() as db:
        doc_type = db.execute(
            select(DocumentType).where(DocumentType.code == "trade_registration", DocumentType.deleted_at.is_(None))
        ).scalar_one_or_none()
        if doc_type is None:
            return {**stats, "error": "trade_registration document type not found"}

        stats["type_rows"] = 1
        if doc_type.has_expiry:
            stats["type_has_expiry_before"] = True
            if apply:
                doc_type.has_expiry = False

        docs = db.execute(
            select(Document).where(
                Document.document_type_id == doc_type.id,
                Document.deleted_at.is_(None),
                Document.valid_until.is_not(None),
            )
        ).scalars().all()
        stats["docs_with_valid_until"] = len(docs)
        for doc in docs:
            stats["samples"].append(
                {
                    "id": str(doc.id),
                    "original_filename": doc.original_filename,
                    "valid_until_before": doc.valid_until.isoformat() if doc.valid_until else None,
                }
            )
            if apply:
                doc.valid_until = None
                stats["docs_cleared"] += 1

        if apply:
            db.commit()
    return stats


def main() -> None:
    apply = "--apply" in sys.argv
    stats = run(apply=apply)
    print(json.dumps(stats, indent=2, ensure_ascii=False))
    if not apply and (stats.get("docs_with_valid_until") or stats.get("type_has_expiry_before")):
        print("Run with --apply to persist.")


if __name__ == "__main__":
    main()
