#!/usr/bin/env python3
"""Seed invoice party label buzzwords from invoice_party_extract defaults.

Dry-run by default.

Run:
  cd backend && ./.venv/bin/python scripts/migrate_party_label_buzzwords.py
  cd backend && ./.venv/bin/python scripts/migrate_party_label_buzzwords.py --apply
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
from app.services.matchers.invoice_party_extract import (
    PARTY_LABEL_GARBAGE_DEFAULTS,
    PARTY_RECIPIENT_LABEL_DEFAULTS,
    PARTY_SECTION_STOP_DEFAULTS,
    PARTY_SENDER_LABEL_DEFAULTS,
)

SOURCE_PRIORITY = 150


def _entries() -> list[tuple[str, str, str | None, bool]]:
    rows: list[tuple[str, str, str | None, bool]] = []
    for idx, label in enumerate(PARTY_RECIPIENT_LABEL_DEFAULTS, start=1):
        rows.append((f"HM-PL-{idx:02d}", "party_recipient_label", label, False))
    base = len(PARTY_RECIPIENT_LABEL_DEFAULTS)
    for idx, label in enumerate(PARTY_SENDER_LABEL_DEFAULTS, start=1):
        rows.append((f"HM-PL-{base + idx:02d}", "party_sender_label", label, False))
    base += len(PARTY_SENDER_LABEL_DEFAULTS)
    for idx, label in enumerate(PARTY_SECTION_STOP_DEFAULTS, start=1):
        rows.append((f"HM-PL-{base + idx:02d}", "party_section_stop", label, False))
    base += len(PARTY_SECTION_STOP_DEFAULTS)
    for idx, label in enumerate(PARTY_LABEL_GARBAGE_DEFAULTS, start=1):
        rows.append((f"HM-PL-{base + idx:02d}", "party_label_garbage", label, False))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Persist missing buzzword rows")
    args = parser.parse_args()

    entries = _entries()
    db = SessionLocal()
    try:
        existing = {
            (row.field_key, row.pattern.lower().strip(), bool(row.is_regex))
            for row in db.execute(
                select(
                    DocumentValueBuzzword.field_key,
                    DocumentValueBuzzword.pattern,
                    DocumentValueBuzzword.is_regex,
                ).where(
                    DocumentValueBuzzword.deleted_at.is_(None),
                    DocumentValueBuzzword.is_active.is_(True),
                    DocumentValueBuzzword.field_key.in_(
                        (
                            "party_recipient_label",
                            "party_sender_label",
                            "party_section_stop",
                            "party_label_garbage",
                        )
                    ),
                )
            ).all()
        }

        planned: list[tuple[str, str, str, bool]] = []
        for hm_id, field_key, pattern, is_regex in entries:
            token = (field_key, pattern.lower().strip(), is_regex)
            if token in existing:
                continue
            planned.append((hm_id, field_key, pattern, is_regex))

        print(f"party label entries defined: {len(entries)}")
        print(f"missing buzzword rows: {len(planned)}")
        for hm_id, field_key, pattern, is_regex in planned[:25]:
            print(f"  {hm_id} {field_key}={pattern!r} regex={is_regex}")
        if len(planned) > 25:
            print(f"  ... and {len(planned) - 25} more")

        if not args.apply:
            print("dry-run only (pass --apply to persist)")
            return 0

        for hm_id, field_key, pattern, is_regex in planned:
            db.add(
                DocumentValueBuzzword(
                    id=uuid.uuid4(),
                    field_key=field_key,
                    locale=None,
                    pattern=pattern,
                    priority=SOURCE_PRIORITY,
                    is_regex=is_regex,
                    is_active=True,
                )
            )
        db.commit()
        print(f"inserted {len(planned)} buzzword rows")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
