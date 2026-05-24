#!/usr/bin/env python3
"""Migrate classification_arbitrator labels/regex to document_value_buzzwords.

Dry-run by default. Legacy arbitrator code remains authoritative until HM-06.

Run:
  cd backend && ./.venv/bin/python scripts/migrate_arbitrator_to_buzzwords.py
  cd backend && ./.venv/bin/python scripts/migrate_arbitrator_to_buzzwords.py --apply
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

# Mirror of classification_arbitrator.py label tuples and regex (lines 6–63).
ARBITRATOR_ENTRIES: list[tuple[str, str, str | None, bool]] = [
    # (hm_id, field_key, pattern, is_regex)
    *[(f"HM-AR-01", "arbitrator_statement_label", label, False) for label in (
        "kontoauszug", "kontoauszüge", "kontoauszuege", "bank statement", "account statement",
        "kontoumsätze", "kontoumsaetze",
    )],
    *[(f"HM-AR-02", "arbitrator_order_label", label, False) for label in (
        "bestellung", "bestellnummer", "purchase order", "order number", "po number", "auftrag",
    )],
    *[(f"HM-AR-03", "arbitrator_invoice_label", label, False) for label in (
        "rechnung", "invoice", "faktura", "rechnungsnummer", "invoice number",
    )],
    *[(f"HM-AR-04", "arbitrator_transaction_keyword", label, False) for label in (
        "soll", "haben", "saldo", "umsatz", "buchung",
    )],
    *[(f"HM-AR-05", "arbitrator_bank_keyword", label, False) for label in (
        "sparkasse", "volksbank", "deutsche bank", "commerzbank", "santander", "ing-diba", "postbank",
    )],
    *[(f"HM-AR-06", "arbitrator_position_keyword", label, False) for label in (
        "positionsliste", "artikel", "menge", "stück", "pos.", "line item", "quantity",
    )],
    (
        "HM-AR-07",
        "arbitrator_order_nr_regex",
        r"(?:bestell(?:nummer|nr\.?|[-\s]?nr)|purchase\s+order|order(?:\s+number|\s+no\.?)?|po(?:\s+number|\s+nr\.?)?)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
        True,
    ),
    (
        "HM-AR-08",
        "arbitrator_fv_invoice_regex",
        r"\bfaktura\s+fv\s+\d+\s*/\s*\d{2,4}\b",
        True,
    ),
    (
        "HM-AR-09",
        "arbitrator_fs_invoice_regex",
        r"\bfaktura\s+fs\s+\d+\s*/\s*\d{4}\b",
        True,
    ),
    (
        "HM-AR-10",
        "arbitrator_invoice_nr_regex",
        r"(?:rechnungs(?:nummer|nr\.?|[-\s]?nr)|invoice(?:\s+number|\s+no\.?)?|faktura(?:\s+nr\.?)?|rechnung(?:\s+nummer)?)\s*[:#\-]?\s*((?:FV\s*)?[0-9]{1,4}[./-][0-9]{1,2}(?:[./-][0-9]{1,4})?)",
        True,
    ),
    (
        "HM-AR-11",
        "arbitrator_iban_regex",
        r"\b([A-Z]{2}\s?[0-9]{2}(?:\s?[A-Z0-9]){11,30})\b",
        True,
    ),
    (
        "HM-AR-12",
        "arbitrator_invoice_attachment_regex",
        r"anhang.*rg[-_]?nr|anhang_rg|anhang\s+zur\s+rechnung",
        True,
    ),
]

SOURCE_PRIORITY = 150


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
                    DocumentValueBuzzword.is_active.is_(True),
                    DocumentValueBuzzword.field_key.like("arbitrator_%"),
                )
            ).all()
        }

        planned: list[tuple[str, str, str, bool]] = []
        for hm_id, field_key, pattern, is_regex in ARBITRATOR_ENTRIES:
            token = (field_key, pattern.lower().strip(), is_regex)
            if token in existing:
                continue
            planned.append((hm_id, field_key, pattern, is_regex))

        print(f"arbitrator entries defined: {len(ARBITRATOR_ENTRIES)}")
        print(f"missing buzzword rows: {len(planned)}")
        for hm_id, field_key, pattern, is_regex in planned[:25]:
            kind = "regex" if is_regex else "literal"
            preview = pattern if len(pattern) <= 60 else pattern[:57] + "..."
            print(f"  + [{hm_id}] {field_key} ({kind}): {preview!r}")
        if len(planned) > 25:
            print(f"  ... and {len(planned) - 25} more")

        if not args.apply:
            print("dry-run only (pass --apply to insert)")
            return 0

        inserted = 0
        for _hm_id, field_key, pattern, is_regex in planned:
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
            inserted += 1
        db.commit()
        print(f"inserted: {inserted}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
