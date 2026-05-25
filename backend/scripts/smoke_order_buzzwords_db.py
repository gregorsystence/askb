#!/usr/bin/env python3
"""Verify Bestellung SU buzzwords exist in document_value_buzzwords."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.document_value_buzzword import DocumentValueBuzzword

_REQUIRED = {
    "doc_type_purchase_order": {
        "bestellung",
        "lieferanschrift",
        "rechnungsanschrift",
        "leistungszeitraum",
        "askb anlagenservice",
    },
    "doc_type_required_purchase_order": {
        "bestellung",
        "lieferanschrift",
        "bestellnummer",
    },
    "order_number": {"bestellnummer"},
    "order_contract_number": {"vertragsnummer"},
    "order_service_period": {"leistungszeitraum"},
    "order_delivery_section": {"lieferanschrift"},
    "order_billing_section": {"rechnungsanschrift"},
    "order_auftragnehmer": {"auftragnehmer"},
    "order_mandant": {"askb anlagenservice"},
    "order_su_signal": {"subunternehmer", "auftragnehmer"},
}


def main() -> None:
    engine = create_engine(Settings().database_url)
    with Session(engine) as db:
        for field_key, patterns in _REQUIRED.items():
            rows = db.execute(
                select(DocumentValueBuzzword.pattern, DocumentValueBuzzword.is_regex).where(
                    DocumentValueBuzzword.field_key == field_key,
                    DocumentValueBuzzword.deleted_at.is_(None),
                    DocumentValueBuzzword.is_active.is_(True),
                )
            ).all()
            existing = {str(r[0]).strip().lower() for r in rows if not r[1]}
            missing = {p.lower() for p in patterns} - existing
            if missing:
                raise SystemExit(f"FAIL: {field_key} missing patterns: {sorted(missing)}")
        regex_rows = db.execute(
            select(DocumentValueBuzzword.pattern).where(
                DocumentValueBuzzword.field_key == "order_number",
                DocumentValueBuzzword.is_regex.is_(True),
                DocumentValueBuzzword.deleted_at.is_(None),
                DocumentValueBuzzword.is_active.is_(True),
            )
        ).all()
        if not regex_rows:
            raise SystemExit("FAIL: order_number regex DE pattern missing")
        total = db.execute(
            select(func.count()).select_from(DocumentValueBuzzword).where(
                DocumentValueBuzzword.deleted_at.is_(None),
                DocumentValueBuzzword.is_active.is_(True),
                DocumentValueBuzzword.field_key.like("order_%"),
            )
        ).scalar_one()
        if int(total or 0) < 8:
            raise SystemExit(f"FAIL: expected >=8 order_* buzzwords, got {total}")
    print("smoke_order_buzzwords_db_ok")


if __name__ == "__main__":
    main()
