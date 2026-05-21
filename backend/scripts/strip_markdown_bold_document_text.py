#!/usr/bin/env python3
"""Remove literal ** markers from documents.ocr_text and translation_text_de.

Usage:
    .venv/bin/python scripts/strip_markdown_bold_document_text.py
    .venv/bin/python scripts/strip_markdown_bold_document_text.py --apply
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import or_, select

from app.core.db import SessionLocal
from app.models.document import Document, DocumentType


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    db = SessionLocal()
    updated = 0
    try:
        rows = db.execute(
            select(Document)
            .join(DocumentType, DocumentType.id == Document.document_type_id)
            .where(
                Document.deleted_at.is_(None),
                DocumentType.deleted_at.is_(None),
                or_(
                    Document.ocr_text.like("%**%"),
                    Document.translation_text_de.like("%**%"),
                ),
            )
        ).scalars().all()
        for row in rows:
            changed = False
            if row.ocr_text and "**" in row.ocr_text:
                row.ocr_text = row.ocr_text.replace("**", "")
                changed = True
            if row.translation_text_de and "**" in row.translation_text_de:
                row.translation_text_de = row.translation_text_de.replace("**", "")
                changed = True
            if changed:
                updated += 1
        if args.apply:
            db.commit()
        else:
            db.rollback()
    finally:
        db.close()

    print({"apply": bool(args.apply), "candidates": updated})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
