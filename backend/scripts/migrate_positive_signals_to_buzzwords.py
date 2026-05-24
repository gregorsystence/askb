#!/usr/bin/env python3
"""Migrate classification_validate._POSITIVE_SIGNALS to document_value_buzzwords.

Run:
  cd backend && ./.venv/bin/python scripts/migrate_positive_signals_to_buzzwords.py
  cd backend && ./.venv/bin/python scripts/migrate_positive_signals_to_buzzwords.py --apply
"""
from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document_value_buzzword import DocumentValueBuzzword
from app.services.matchers.classification_validate import _POSITIVE_SIGNALS

_REQUIRED_PREFIX = "doc_type_required_"


def _field_key(doc_type_code: str) -> str:
    return f"{_REQUIRED_PREFIX}{doc_type_code}"


def _is_regex_pattern(pattern: str) -> bool:
    raw = str(pattern or "").strip()
    return raw.startswith(r"\b") or "(" in raw or "|" in raw


def migrate(*, apply: bool) -> int:
    inserted = 0
    skipped = 0
    with SessionLocal() as db:
        for doc_type_code, signals in _POSITIVE_SIGNALS.items():
            for idx, pattern in enumerate(signals):
                field_key = _field_key(doc_type_code)
                existing = db.execute(
                    select(DocumentValueBuzzword.id).where(
                        DocumentValueBuzzword.deleted_at.is_(None),
                        DocumentValueBuzzword.field_key == field_key,
                        DocumentValueBuzzword.pattern == pattern,
                    )
                ).scalar_one_or_none()
                if existing:
                    skipped += 1
                    continue
                if not apply:
                    inserted += 1
                    continue
                row = DocumentValueBuzzword(
                    id=uuid.uuid4(),
                    field_key=field_key,
                    pattern=pattern,
                    locale="de",
                    priority=500 - idx,
                    is_regex=_is_regex_pattern(pattern),
                    is_active=True,
                )
                db.add(row)
                inserted += 1
        if apply:
            db.commit()
    print(f"migrate_positive_signals_to_buzzwords inserted={inserted} skipped={skipped} apply={apply}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    return migrate(apply=bool(args.apply))


if __name__ == "__main__":
    raise SystemExit(main())
