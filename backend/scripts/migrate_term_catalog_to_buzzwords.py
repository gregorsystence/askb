#!/usr/bin/env python3
"""Migrate hardcoded term_catalog entries to document_value_buzzwords (dry-run by default).

Run:
  cd backend && ./.venv/bin/python scripts/migrate_term_catalog_to_buzzwords.py
  cd backend && ./.venv/bin/python scripts/migrate_term_catalog_to_buzzwords.py --apply
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document_value_buzzword import DocumentValueBuzzword

# Mirror of email_bool._match_document_type_terms.term_catalog (Phase 2 migration source).
TERM_CATALOG: list[tuple[str, tuple[str, ...]]] = [
    ("a1", ("formular a1", "a1-bescheinigung", "a1 bescheinigung", "a1-formular", "formularz a1", "zaświadczenie a1", "zaswiadczenie a1", "certificate a1")),
    ("first_aid_certificate", ("ersthelfer", "first aid", "pierwsza pomoc", "pierwszej pomocy")),
    ("trade_registration", ("gewerbeanmeldung", "dzialalnosc gospodarcza", "trade registration")),
    (
        "tax_certificate",
        (
            "steuerbescheinigung",
            "steuerbescheid",
            "steuerschuldnerschaft",
            "freistellungsbescheinigung",
            "bescheinigung in steuersachen",
            "ust-id",
            "steuer-id",
            "finanzamt",
            "urzad skarbowy",
            "§13b",
            "§ 13b",
        ),
    ),
    ("insurance", ("versicherung", "insurance", "oc polisa", "polisa", "versicherungsbestätigung", "haftpflicht")),
    ("forklift_license", ("staplerschein", "forklift", "wozek widlowy", "gabelstapler")),
    ("lift_platform_license", ("hubarbeitsbühne", "hubarbeitsbuehne", "hebebühne", "hebebuehne", "arbeitsbühne", "arbeitsbuehne", "lift platform", "podest ruchomy")),
    ("welder_pass", ("schweisserpass", "schweißerpass", "schweisser", "schweißer", "spawacz", "welding certificate")),
    ("contract", ("vertrag", "verträge", "contract", "rahmenvertrag", "umowa")),
    ("customer_timesheet", ("customer timesheet", "timesheet customer", "kundenzeiten")),
    ("subcontractor_timesheet", ("stundenzettel", "timesheet", "godziny")),
    ("subcontractor_invoice", ("rechnung", "invoice", "faktura", "faktura nr", "fv/", "fv ", "rechnungskorrektur", "korrekturrechnung", "gutschrift", "credit note")),
    ("purchase_order", ("bestellung", "purchase order", "po-", "auftrag", "order number")),
    ("bank_statement", ("kontoauszug", "bank statement", "kontoumsätze", "kontoumsaetze")),
    ("order_attachment", ("anhang bestellung", "attachment order", "bestellung anhang")),
    ("contract_attachment", ("anhang vertrag", "attachment contract", "vertrag anhang")),
    ("construction_plan", ("baustellenplan", "bauplan", "construction plan")),
]


def _field_key(doc_type_code: str) -> str:
    return f"doc_type_{doc_type_code}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Persist missing buzzword rows")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        existing = {
            (row.field_key, row.pattern.lower().strip())
            for row in db.execute(
                select(DocumentValueBuzzword.field_key, DocumentValueBuzzword.pattern).where(
                    DocumentValueBuzzword.deleted_at.is_(None),
                    DocumentValueBuzzword.is_active.is_(True),
                )
            ).all()
        }
        planned: list[tuple[str, str, str]] = []
        for code, terms in TERM_CATALOG:
            field_key = _field_key(code)
            for term in terms:
                pattern = str(term).strip()
                if not pattern:
                    continue
                token = (field_key, pattern.lower())
                if token in existing:
                    continue
                planned.append((field_key, pattern, code))

        print(f"term_catalog codes: {len(TERM_CATALOG)}")
        print(f"missing buzzword rows: {len(planned)}")
        for field_key, pattern, code in planned[:20]:
            print(f"  + {field_key}: {pattern!r} ({code})")
        if len(planned) > 20:
            print(f"  ... and {len(planned) - 20} more")

        if not args.apply:
            print("dry-run only (pass --apply to insert)")
            return 0

        inserted = 0
        for field_key, pattern, _code in planned:
            db.add(
                DocumentValueBuzzword(
                    field_key=field_key,
                    locale=None,
                    pattern=pattern,
                    priority=100,
                    is_regex=False,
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
