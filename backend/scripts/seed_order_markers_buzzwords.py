#!/usr/bin/env python3
"""Seed DB-driven purchase-order (Bestellung) markers into document_value_buzzwords.

Idempotent. Stores the deterministic, document-derived markers for the two
Bestellung layouts (incoming customer->ASKB, outgoing ASKB->subcontractor) plus
project/order/contract number regexes and the collision-exclusion markers that
keep a Bestellung apart from Rechnung / Lieferschein / Auftragsbestätigung.

These are consumed by ``app.services.matchers.order_buzzwords`` loaders (used by
``order_bool`` for extraction + direction) and mirror the hardcoded constants in
``classification_arbitrator`` (the frozen signal layer cannot load the DB).

Field-key namespace:
  order_hard               -> shared anchor markers (Bestellung / Bestellnummer)
  order_incoming_marker    -> incoming layout (Einkäufer / Lieferantenanschrift ...)
  order_outgoing_marker    -> outgoing layout (Vertragsnummer / Nachunternehmer ...)
  order_structural         -> shared structure (Lieferanschrift / Liefertermin ...)
  order_project_number     -> regex for Projekt-Nr.
  order_number             -> regex for corpus order-number formats (merged in order_bool)
  order_contract_number    -> literal labels for Vertragsnummer
  order_exclusion          -> AB / Lieferschein / Rechnung headers (route away from order)

Run:
  cd backend && ./.venv/bin/python scripts/seed_order_markers_buzzwords.py
  cd backend && ./.venv/bin/python scripts/seed_order_markers_buzzwords.py --apply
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
PRIORITY_DIRECTION = 200
PRIORITY_STRUCTURE = 120
PRIORITY_EXCLUSION = 400
PRIORITY_REGEX = 300

# (field_key, pattern, is_regex, priority)
ENTRIES: list[tuple[str, str, bool, int]] = [
    # --- shared hard anchors ---
    ("order_hard", "bestellung", False, PRIORITY_HARD),
    ("order_hard", "bestellnummer", False, PRIORITY_HARD),
    ("order_hard", "bestell-nr", False, PRIORITY_HARD),
    ("order_hard", "purchase order", False, PRIORITY_HARD),
    # --- incoming layout (customer -> ASKB) ---
    ("order_incoming_marker", "einkäufer", False, PRIORITY_DIRECTION),
    ("order_incoming_marker", "einkaeufer", False, PRIORITY_DIRECTION),
    ("order_incoming_marker", "ihre lieferantennummer", False, PRIORITY_DIRECTION),
    ("order_incoming_marker", "unsere kundennummer", False, PRIORITY_DIRECTION),
    ("order_incoming_marker", "incoterms", False, PRIORITY_DIRECTION),
    ("order_incoming_marker", "einkaufsbedingungen", False, PRIORITY_DIRECTION),
    ("order_incoming_marker", "lieferantenanschrift", False, PRIORITY_DIRECTION),
    # --- outgoing layout (ASKB -> subcontractor) ---
    ("order_outgoing_marker", "vertragsnummer", False, PRIORITY_DIRECTION),
    ("order_outgoing_marker", "leistungsbeschreibung", False, PRIORITY_DIRECTION),
    ("order_outgoing_marker", "nachunternehmer", False, PRIORITY_DIRECTION),
    ("order_outgoing_marker", "bestellbetrag", False, PRIORITY_DIRECTION),
    ("order_outgoing_marker", "regiestunden", False, PRIORITY_DIRECTION),
    ("order_outgoing_marker", "info@askb.eu", False, PRIORITY_DIRECTION),
    ("order_outgoing_marker", "askb anlagenservice", False, PRIORITY_DIRECTION),
    # --- shared structure ---
    ("order_structural", "lieferanschrift", False, PRIORITY_STRUCTURE),
    ("order_structural", "rechnungsanschrift", False, PRIORITY_STRUCTURE),
    ("order_structural", "liefertermin", False, PRIORITY_STRUCTURE),
    ("order_structural", "zahlungsbedingungen", False, PRIORITY_STRUCTURE),
    ("order_structural", "leistungszeitraum", False, PRIORITY_STRUCTURE),
    ("order_structural", "position", False, PRIORITY_STRUCTURE),
    # --- project number (regex) ---
    ("order_project_number", r"projekt[-\s]?nr\.?\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})", True, PRIORITY_REGEX),
    ("order_project_number", r"projekt\s*[:#]\s*([A-Z0-9][A-Z0-9/.\-]{2,})", True, PRIORITY_REGEX),
    # --- order number corpus formats (merged into order_bool patterns) ---
    ("order_number", r"\b(\d{9}-\d{9}-\d{3})\b", True, PRIORITY_REGEX),
    ("order_number", r"bestellung\s+(\d{6})\b", True, PRIORITY_REGEX),
    # --- contract number literal labels ---
    ("order_contract_number", "vertragsnummer", False, PRIORITY_STRUCTURE),
    # --- collision exclusion (NOT a purchase_order) ---
    ("order_exclusion", "auftragsbestätigung", False, PRIORITY_EXCLUSION),
    ("order_exclusion", "auftragsbestaetigung", False, PRIORITY_EXCLUSION),
    ("order_exclusion", "lieferschein", False, PRIORITY_EXCLUSION),
    ("order_exclusion", "lieferscheinnummer", False, PRIORITY_EXCLUSION),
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
                    DocumentValueBuzzword.field_key.like("order_%"),
                )
            ).all()
        }

        planned = [
            (field_key, pattern, is_regex, priority)
            for field_key, pattern, is_regex, priority in ENTRIES
            if (field_key, pattern.lower().strip(), is_regex) not in existing
        ]

        print(f"order markers defined: {len(ENTRIES)}")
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
