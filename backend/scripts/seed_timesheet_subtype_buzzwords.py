#!/usr/bin/env python3
"""Seed DB-driven timesheet subtype markers into document_value_buzzwords.

Idempotent. Stores the deterministic, document-derived markers for the three
timesheet formats (tisoware / standard_a / standard_b / kinetics) plus the shared
invoice-attachment collision exclusion. These are consumed by
``app.services.matchers.timesheet_subtype`` (NOT by the generic
``doc_type_*`` classifier) so timesheet subtype detection stays isolated and
DB-driven with no vendor hardcodes in the orchestration layers.

Field-key namespace:
  timesheet_subtype_<subtype>_hard       -> unique anchor marker
  timesheet_subtype_<subtype>_structure  -> supporting / structure marker
  timesheet_exclusion                    -> routes collision to invoice_attachment

Run:
  cd backend && ./.venv/bin/python scripts/seed_timesheet_subtype_buzzwords.py
  cd backend && ./.venv/bin/python scripts/seed_timesheet_subtype_buzzwords.py --apply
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

PRIORITY_HARD = 300
PRIORITY_STRUCTURE = 120
PRIORITY_EXCLUSION = 400

# (field_key, pattern, is_regex, priority)
ENTRIES: list[tuple[str, str, bool, int]] = [
    # --- tisoware (StundenErfassung) ---
    ("timesheet_subtype_tisoware_hard", "tisoware", False, PRIORITY_HARD),
    # Additional hard anchors: Atoria copyright and Seriennummer appear on every Tisoware page footer.
    ("timesheet_subtype_tisoware_hard", "atoria", False, PRIORITY_HARD),
    ("timesheet_subtype_tisoware_structure", "monatsübersicht", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_tisoware_structure", "monatsubersicht", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_tisoware_structure", "personalnr", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_tisoware_structure", "kostenstelle", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_tisoware_structure", "personengrp", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_tisoware_structure", "subcontractor hours", False, PRIORITY_STRUCTURE),
    # Additional structure markers found in every Tisoware monthly overview
    ("timesheet_subtype_tisoware_structure", "bruttosollzeit", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_tisoware_structure", "istzeit", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_tisoware_structure", "998-subunternehmer", False, PRIORITY_STRUCTURE),
    # --- standard_a (ASKB Stundennachweis) ---
    ("timesheet_subtype_standard_a_hard", "askb anlagenservice", False, PRIORITY_HARD),
    ("timesheet_subtype_standard_a_structure", "stundennachweis", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_standard_a_structure", "bestätigung der geleisteten stunden", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_standard_a_structure", "ort der leistungserbringung", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_standard_a_structure", "stunden gesamt", False, PRIORITY_STRUCTURE),
    # --- standard_b (IFT Arbeitszeitnachweis) ---
    ("timesheet_subtype_standard_b_hard", "international facility technologies", False, PRIORITY_HARD),
    ("timesheet_subtype_standard_b_hard", "ift gmbh", False, PRIORITY_HARD),
    ("timesheet_subtype_standard_b_structure", "arbeitszeitnachweis", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_standard_b_structure", "ort der baustelle", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_standard_b_structure", "unterschrift vorgesetzter", False, PRIORITY_STRUCTURE),
    # --- kinetics (Kinetics Germany GmbH Stundenerfassung) ---
    ("timesheet_subtype_kinetics_hard", "kinetics germany gmbh", False, PRIORITY_HARD),
    ("timesheet_subtype_kinetics_structure", "stundenerfassung", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_kinetics_structure", "name monteur", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_kinetics_structure", "auftragsnummer", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_kinetics_structure", "baustelle", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_kinetics_structure", "kalender-woche", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_kinetics_structure", "zeit kommt", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_kinetics_structure", "arbeitszeit gesamt", False, PRIORITY_STRUCTURE),
    ("timesheet_subtype_kinetics_structure", "personal-nr", False, PRIORITY_STRUCTURE),
    # --- shared collision exclusion (route to invoice_attachment) ---
    ("timesheet_exclusion", "anhang zur rechnung", False, PRIORITY_EXCLUSION),
    ("timesheet_exclusion", "gesamtbetrag netto", False, PRIORITY_EXCLUSION),
    ("timesheet_exclusion", "stundensatz", False, PRIORITY_EXCLUSION),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Persist missing buzzword rows")
    args = parser.parse_args()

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
                    DocumentValueBuzzword.field_key.like("timesheet_%"),
                )
            ).all()
        }

        planned = [
            (field_key, pattern, is_regex, priority)
            for field_key, pattern, is_regex, priority in ENTRIES
            if (field_key, pattern.lower().strip(), is_regex) not in existing
        ]

        print(f"timesheet subtype markers defined: {len(ENTRIES)}")
        print(f"missing buzzword rows: {len(planned)}")
        for field_key, pattern, is_regex, priority in planned:
            kind = "regex" if is_regex else "literal"
            print(f"  + {field_key} ({kind}, p{priority}): {pattern!r}")

        if not args.apply:
            print("dry-run only (pass --apply to insert)")
            return 0

        inserted = 0
        for field_key, pattern, is_regex, priority in planned:
            db.add(
                DocumentValueBuzzword(
                    id=uuid.uuid4(),
                    field_key=field_key,
                    locale=None,
                    pattern=pattern,
                    priority=priority,
                    is_regex=is_regex,
                    is_active=True,
                )
            )
            inserted += 1
        db.commit()
        print(f"inserted: {inserted}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
