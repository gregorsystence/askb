#!/usr/bin/env python3
"""Smoke: order_bool positive/negative + filename builder."""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.matchers.order_bool import evaluate
from app.services.matchers.types import InputContext
from app.services.order_file_storage import build_order_filename


def main() -> int:
    positive = evaluate(
        InputContext(
            doc_type_code="purchase_order",
            text_original="Bestellnummer: PO-2026-001 vom 15.03.2026",
            text_german="Bestellnummer: PO-2026-001 vom 15.03.2026",
        )
    )
    assert positive.accepted_fields.get("order_number") == "PO-2026-001", positive.accepted_fields
    assert positive.accepted_fields.get("order_date") == "2026-03-15", positive.accepted_fields

    negative = evaluate(
        InputContext(
            doc_type_code="purchase_order",
            text_original="Allgemeine Mitteilung ohne Bestellnummer",
        )
    )
    assert "order_number" in negative.required_missing

    filename = build_order_filename(
        bucket="kunde",
        order_date=date(2026, 3, 15),
        order_number="PO-2026-001",
        entity_name="Muster Kunde GmbH",
    )
    assert filename == "20260315_orderkunde_muster_kunde_gmbh_po_2026_001.pdf", filename

    su_filename = build_order_filename(
        bucket="subunternehmer",
        order_date=date(2026, 3, 15),
        order_number="SU-77",
        entity_name="Max Mustermann",
    )
    assert su_filename.startswith("20260315_ordersu_max_mustermann_su_77"), su_filename

    print("order_bool_smoke_ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
