#!/usr/bin/env python3
"""Smoke: bank_statement_bool positive/negative + filename builder."""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.models.mandant import Mandant
from app.models.mandant_bank import MandantBank
from app.services.bank_file_storage import build_bank_statement_filename
from app.services.matchers.bank_statement_bool import evaluate
from app.services.matchers.types import InputContext


def main() -> int:
    negative = evaluate(
        InputContext(
            doc_type_code="bank_statement",
            text_original="Allgemeine Information ohne Kontoauszug",
        )
    )
    assert "period_start" in negative.required_missing

    filename = build_bank_statement_filename(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 31),
        bank_name="Sparkasse",
        mandant_name="ASKB Anlagenservice",
    )
    assert filename == "20260101-20260131_sparkasse_askb_anlagenservice.pdf", filename

    db = SessionLocal()
    try:
        mandant = Mandant(
            id=uuid4(),
            company_name="Smoke Mandant GmbH",
            company_name_normalized="smoke_mandant_gmbh",
            country="Deutschland",
            status="active",
        )
        db.add(mandant)
        db.flush()
        bank = MandantBank(
            id=uuid4(),
            mandant_id=mandant.id,
            mandant_firma=mandant.company_name,
            bankname="Commerzbank",
            iban="DE89370400440532013000",
            bank_aktiv=True,
        )
        db.add(bank)
        db.commit()

        positive = evaluate(
            InputContext(
                doc_type_code="bank_statement",
                text_original=(
                    "Kontoauszug 01.01.2026 - 31.01.2026\n"
                    "IBAN: DE89 3704 0044 0532 0130 00"
                ),
                prematch_entity_kind="mandant",
                prematch_entity_id=str(mandant.id),
            ),
            db=db,
        )
        assert positive.accepted_fields.get("iban") == "DE89370400440532013000", positive.accepted_fields
        assert positive.accepted_fields.get("bank_id") == str(bank.id), positive.accepted_fields
        assert positive.accepted_fields.get("period_start") == "2026-01-01", positive.accepted_fields

        db.delete(bank)
        db.delete(mandant)
        db.commit()
    finally:
        db.close()

    print("bank_statement_bool_smoke_ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
