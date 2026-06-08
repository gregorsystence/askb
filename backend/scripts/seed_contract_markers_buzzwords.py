#!/usr/bin/env python3
"""Seed DB-driven contract (Vertrag) markers into document_value_buzzwords.

Idempotent. Stores the deterministic, corpus-derived markers for the contracts
umbrella (SU-Scheine principle: many subtype codes -> documents_contracts):
werkvertrag / rahmenvertrag / nda / contract_amendment / equipmentliste /
ehs_terms / agb_subcontractor / workpackage, plus the AG/AN preamble markers,
the contract-number regexes, the signature markers and the collision-exclusion
markers that keep a contract apart from Rechnung / Bestellung / Timesheet.

These are consumed by ``app.services.matchers.contract_buzzwords`` loaders (used
by ``contract_bool`` for subtype + extraction) and mirror the hardcoded constants
in ``classification_arbitrator`` (the frozen signal layer cannot load the DB).

Field-key namespace:
  contract_hard                    -> shared anchor markers (Vertrag / Werkvertrag ...)
  contract_subtype_<code>          -> per-subtype discriminator markers
  contract_praeambel               -> AG/AN preamble (nachfolgend auftraggeber ...)
  contract_exclusion               -> Rechnung / Lieferschein / Stundenzettel headers
  contract_number                  -> regex for Vertragsnummer (merged in contract_bool)
  contract_signature_marker        -> signed markers (unterschrift / gez. / signiert ...)

Run:
  cd backend && ./.venv/bin/python scripts/seed_contract_markers_buzzwords.py
  cd backend && ./.venv/bin/python scripts/seed_contract_markers_buzzwords.py --apply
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
PRIORITY_SUBTYPE = 260
PRIORITY_PRAEAMBEL = 200
PRIORITY_SIGNATURE = 180
PRIORITY_EXCLUSION = 400
PRIORITY_REGEX = 300

# (field_key, pattern, is_regex, priority)
ENTRIES: list[tuple[str, str, bool, int]] = [
    # --- shared hard anchors (a strong contract header / preamble) ---
    ("contract_hard", "werkvertrag", False, PRIORITY_HARD),
    ("contract_hard", "rahmenvertrag", False, PRIORITY_HARD),
    ("contract_hard", "geheimhaltungsvereinbarung", False, PRIORITY_HARD),
    ("contract_hard", "vertrag zwischen", False, PRIORITY_HARD),
    ("contract_hard", "allgemeine vertragsbedingungen", False, PRIORITY_HARD),
    ("contract_hard", "vertragsbedingungen für nachunternehmer", False, PRIORITY_HARD),
    ("contract_hard", "ehs-bestimmungen", False, PRIORITY_HARD),
    ("contract_hard", "equipmentliste", False, PRIORITY_HARD),
    ("contract_hard", "workpackage", False, PRIORITY_HARD),
    # --- subtype: werkvertrag ---
    ("contract_subtype_werkvertrag", "werkvertrag", False, PRIORITY_SUBTYPE),
    # --- subtype: rahmenvertrag ---
    ("contract_subtype_rahmenvertrag", "rahmenvertrag", False, PRIORITY_SUBTYPE),
    ("contract_subtype_rahmenvertrag", "rahmenvertrag für subunternehmer", False, PRIORITY_SUBTYPE),
    # --- subtype: nda ---
    ("contract_subtype_nda", "geheimhaltungsvereinbarung", False, PRIORITY_SUBTYPE),
    ("contract_subtype_nda", "geheimhaltung", False, PRIORITY_SUBTYPE),
    ("contract_subtype_nda", "verschwiegenheit", False, PRIORITY_SUBTYPE),
    ("contract_subtype_nda", "vertrauliche informationen", False, PRIORITY_SUBTYPE),
    ("contract_subtype_nda", "vertraulichkeitsvereinbarung", False, PRIORITY_SUBTYPE),
    ("contract_subtype_nda", "non-disclosure", False, PRIORITY_SUBTYPE),
    # --- subtype: contract_amendment (Nachtrag / Ergänzung) ---
    ("contract_subtype_contract_amendment", "ergänzung zum werkvertrag", False, PRIORITY_SUBTYPE),
    ("contract_subtype_contract_amendment", "ergaenzung zum werkvertrag", False, PRIORITY_SUBTYPE),
    ("contract_subtype_contract_amendment", "ergänzung zum vertrag", False, PRIORITY_SUBTYPE),
    ("contract_subtype_contract_amendment", "ergänzung zum rahmenvertrag", False, PRIORITY_SUBTYPE),
    ("contract_subtype_contract_amendment", "nachtrag zum werkvertrag", False, PRIORITY_SUBTYPE),
    ("contract_subtype_contract_amendment", "nachtrag zum vertrag", False, PRIORITY_SUBTYPE),
    ("contract_subtype_contract_amendment", "nachtrag", False, PRIORITY_SUBTYPE),
    ("contract_subtype_contract_amendment", "ergänzung terminplan", False, PRIORITY_SUBTYPE),
    ("contract_subtype_contract_amendment", "projektergänzung", False, PRIORITY_SUBTYPE),
    ("contract_subtype_contract_amendment", "vertragsergänzung", False, PRIORITY_SUBTYPE),
    # hard anchor: standalone "ergänzung" + "nachtrag" — these words appear on every page of a
    # contract supplement and never in invoices/bank statements (weight > PRIORITY_HARD so they
    # beat generic contract_hard markers when co-occurring with Werkvertrag context).
    ("contract_hard", "ergänzung zum werkvertrag", False, 350),
    ("contract_hard", "nachtrag zum werkvertrag", False, 350),
    # --- subtype: equipmentliste ---
    ("contract_subtype_equipmentliste", "equipmentliste", False, PRIORITY_SUBTYPE),
    ("contract_subtype_equipmentliste", "equipment liste", False, PRIORITY_SUBTYPE),
    # --- subtype: ehs_terms ---
    ("contract_subtype_ehs_terms", "ehs-bestimmungen", False, PRIORITY_SUBTYPE),
    ("contract_subtype_ehs_terms", "ehs bestimmungen", False, PRIORITY_SUBTYPE),
    ("contract_subtype_ehs_terms", "environmental, health", False, PRIORITY_SUBTYPE),
    ("contract_subtype_ehs_terms", "nachunternehmer-management", False, PRIORITY_SUBTYPE),
    # --- subtype: agb_subcontractor ---
    ("contract_subtype_agb_subcontractor", "allgemeine vertragsbedingungen für nachunternehmer", False, PRIORITY_SUBTYPE),
    ("contract_subtype_agb_subcontractor", "allgemeine vertragsbedingungen", False, PRIORITY_SUBTYPE),
    ("contract_subtype_agb_subcontractor", "vertragsgrundlagen", False, PRIORITY_SUBTYPE),
    ("contract_subtype_agb_subcontractor", "vob/b", False, PRIORITY_SUBTYPE),
    # --- subtype: workpackage ---
    ("contract_subtype_workpackage", "workpackage", False, PRIORITY_SUBTYPE),
    ("contract_subtype_workpackage", "work package", False, PRIORITY_SUBTYPE),
    ("contract_subtype_workpackage", "projektinformation", False, PRIORITY_SUBTYPE),
    ("contract_subtype_workpackage", "leistungsumfang", False, PRIORITY_SUBTYPE),
    # --- AG/AN preamble (strong contract structure) ---
    ("contract_praeambel", "nachfolgend auftraggeber", False, PRIORITY_PRAEAMBEL),
    ("contract_praeambel", "nachfolgend auftragnehmer", False, PRIORITY_PRAEAMBEL),
    ("contract_praeambel", "auftraggeber (ag)", False, PRIORITY_PRAEAMBEL),
    ("contract_praeambel", "auftragnehmer (an)", False, PRIORITY_PRAEAMBEL),
    ("contract_praeambel", "präambel", False, PRIORITY_PRAEAMBEL),
    ("contract_praeambel", "im folgenden", False, PRIORITY_PRAEAMBEL),
    # --- contract number / project number (regex) ---
    ("contract_number", r"(?:vertragsnummer|vertrags-?nr\.?)\s*[:#\-]?\s*([0-9]{1,3}[-/][0-9]{2,4})", True, PRIORITY_REGEX),
    ("contract_project_number", r"projekt[-\s]?nr\.?\s*[:#\-]?\s*([0-9][0-9/.\-]{4,})", True, PRIORITY_REGEX),
    ("contract_project_number", r"bestell[-\s]?nr\.?\s*[:#\-]?\s*([0-9][0-9/.\-]{4,})", True, PRIORITY_REGEX),
    # --- signature markers (final signed version) ---
    ("contract_signature_marker", "unterschrift", False, PRIORITY_SIGNATURE),
    ("contract_signature_marker", "gez.", False, PRIORITY_SIGNATURE),
    ("contract_signature_marker", "signiert", False, PRIORITY_SIGNATURE),
    ("contract_signature_marker", "unterzeichnet", False, PRIORITY_SIGNATURE),
    ("contract_signature_marker", "im auftrag", False, PRIORITY_SIGNATURE),
    # --- collision exclusion (NOT a contract head; route stays unchanged) ---
    ("contract_exclusion", "rechnungsnummer", False, PRIORITY_EXCLUSION),
    ("contract_exclusion", "rechnung nr", False, PRIORITY_EXCLUSION),
    ("contract_exclusion", "lieferschein", False, PRIORITY_EXCLUSION),
    ("contract_exclusion", "stundenzettel", False, PRIORITY_EXCLUSION),
    ("contract_exclusion", "stundennachweis", False, PRIORITY_EXCLUSION),
    ("contract_exclusion", "auftragsbestätigung", False, PRIORITY_EXCLUSION),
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
                    DocumentValueBuzzword.field_key.like("contract_%"),
                )
            ).all()
        }

        planned = [
            (field_key, pattern, is_regex, priority)
            for field_key, pattern, is_regex, priority in ENTRIES
            if (field_key, pattern.lower().strip(), is_regex) not in existing
        ]

        print(f"contract markers defined: {len(ENTRIES)}")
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
