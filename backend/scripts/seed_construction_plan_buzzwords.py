#!/usr/bin/env python3
"""Seed DB-driven construction_plan (Pläne) markers into document_value_buzzwords.

Idempotent. Covers HVAC/piping engineering plan titelblock markers, pipe-dimension
regex patterns, fire-protection class markers and filename patterns.

Field-key namespace:
  doc_type_construction_plan  -> top-level doc-type signal (triggers classification)

Run:
  cd backend && ./.venv/bin/python scripts/seed_construction_plan_buzzwords.py
  cd backend && ./.venv/bin/python scripts/seed_construction_plan_buzzwords.py --apply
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

PRIORITY_HARD = 350     # unique titelblock fields — no false-positive risk
PRIORITY_HVAC = 300     # HVAC-specific terms
PRIORITY_REGEX = 300    # regex patterns (DN-dimension / scale)

# (field_key, pattern, is_regex, priority)
ENTRIES: list[tuple[str, str, bool, int]] = [
    # --- EN titelblock headers (unique to technical drawings) ---
    ("doc_type_construction_plan", "sheet no:", False, PRIORITY_HARD),
    ("doc_type_construction_plan", "sheet name:", False, PRIORITY_HARD),
    ("doc_type_construction_plan", "sheet date:", False, PRIORITY_HARD),
    ("doc_type_construction_plan", "revision no:", False, PRIORITY_HARD),
    # --- DE titelblock headers ---
    ("doc_type_construction_plan", "blattdatum", False, PRIORITY_HARD),
    ("doc_type_construction_plan", "blattname", False, PRIORITY_HARD),
    ("doc_type_construction_plan", "revisionsnr", False, PRIORITY_HARD),
    ("doc_type_construction_plan", "blatt nr", False, PRIORITY_HARD),
    # --- Fire-protection class (unique — never in invoices/orders/timesheets) ---
    ("doc_type_construction_plan", "rei90", False, PRIORITY_HARD),
    ("doc_type_construction_plan", "bauart bw", False, PRIORITY_HARD),
    # --- HVAC-specific elements ---
    ("doc_type_construction_plan", "brandschutzklappe", False, PRIORITY_HVAC),
    ("doc_type_construction_plan", "volumenstromregler", False, PRIORITY_HVAC),
    ("doc_type_construction_plan", "lüftungssystem", False, PRIORITY_HVAC),
    ("doc_type_construction_plan", "lüftungsanlage", False, PRIORITY_HVAC),
    # --- Construction-level codes (HVAC duct positioning markers) ---
    ("doc_type_construction_plan", "rduk", False, PRIORITY_HVAC),
    ("doc_type_construction_plan", "zwduk", False, PRIORITY_HVAC),
    ("doc_type_construction_plan", "zwdok", False, PRIORITY_HVAC),
    ("doc_type_construction_plan", "uzuk", False, PRIORITY_HVAC),
    ("doc_type_construction_plan", "stok", False, PRIORITY_HVAC),
    # --- Pipe-dimension regex (DN followed by 2-3 digits + length in metres) ---
    ("doc_type_construction_plan", r"dn\d{2,3}\s*-\s*\d+\.\d+\s*m\b", True, PRIORITY_REGEX),
    # --- Scale notation regex ---
    ("doc_type_construction_plan", r"\b1\s*:\s*\d{2,3}\b", True, PRIORITY_REGEX),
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
                    DocumentValueBuzzword.field_key.like("doc_type_construction_plan%"),
                )
            ).all()
        }

        planned = [
            (field_key, pattern, is_regex, priority)
            for field_key, pattern, is_regex, priority in ENTRIES
            if (field_key, pattern.lower().strip(), is_regex) not in existing
        ]

        print(f"construction_plan buzzwords defined: {len(ENTRIES)}")
        print(f"missing rows: {len(planned)}")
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
