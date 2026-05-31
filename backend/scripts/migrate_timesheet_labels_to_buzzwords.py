#!/usr/bin/env python3
"""Mirror hardcoded timesheet labels into document_value_buzzwords (BLOCK H).

Dual-run mirror: legacy hardcoded tuples in timesheet_bool / classification_*
remain authoritative until a parity smoke is green. These rows give the DB a
complete copy so heuristics can later become DB-driven without code deletion.

Field-key namespace (distinct from subtype markers):
  timesheet_label_type    -> _TIMESHEET_TYPE_LABELS (timesheet_bool)
  timesheet_label_period  -> _PERIOD_LABELS
  timesheet_label_hours   -> _HOURS_LABELS

Run:
  cd backend && ./.venv/bin/python scripts/migrate_timesheet_labels_to_buzzwords.py
  cd backend && ./.venv/bin/python scripts/migrate_timesheet_labels_to_buzzwords.py --apply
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
from app.services.matchers import timesheet_bool

SOURCE_PRIORITY = 120


def _entries() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for label in timesheet_bool._TIMESHEET_TYPE_LABELS:
        out.append(("timesheet_label_type", label))
    for label in timesheet_bool._PERIOD_LABELS:
        out.append(("timesheet_label_period", label))
    for label in timesheet_bool._HOURS_LABELS:
        out.append(("timesheet_label_hours", label))
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Persist missing buzzword rows")
    args = parser.parse_args()

    entries = _entries()
    db = SessionLocal()
    try:
        existing = {
            (row.field_key, row.pattern.lower().strip())
            for row in db.execute(
                select(DocumentValueBuzzword.field_key, DocumentValueBuzzword.pattern).where(
                    DocumentValueBuzzword.deleted_at.is_(None),
                    DocumentValueBuzzword.field_key.like("timesheet_label_%"),
                )
            ).all()
        }
        planned = [
            (field_key, pattern)
            for field_key, pattern in entries
            if (field_key, pattern.lower().strip()) not in existing
        ]

        print(f"timesheet label mirror entries: {len(entries)}")
        print(f"missing buzzword rows: {len(planned)}")
        for field_key, pattern in planned:
            print(f"  + {field_key}: {pattern!r}")

        if not args.apply:
            print("dry-run only (pass --apply to insert)")
            return 0

        for field_key, pattern in planned:
            db.add(
                DocumentValueBuzzword(
                    id=uuid.uuid4(),
                    field_key=field_key,
                    locale=None,
                    pattern=pattern,
                    priority=SOURCE_PRIORITY,
                    is_regex=False,
                    is_active=True,
                )
            )
        db.commit()
        print(f"inserted: {len(planned)}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
