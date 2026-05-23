#!/usr/bin/env python3
"""Smoke tests for invoice_correct_bool."""
from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.matchers.invoice_correct_bool import evaluate_invoice_correct, normalize_tax_id
from app.services.matchers.types import InputContext


def test_amount_inconsistent() -> None:
    ctx = InputContext(
        doc_type_code="invoice",
        extracted_features={
            "invoice_nr": "R-1",
            "invoice_date": "2026-01-15",
            "value_gross_euro": "100.00",
            "value_net_euro": "80.00",
            "value_vat_euro": "30.00",
            "tax_exchange": False,
        },
    )
    decision = evaluate_invoice_correct(ctx, db=None)
    assert decision.accepted_fields.get("invoice_correct") is False
    assert "amount_inconsistent" in (decision.accepted_fields.get("invoice_correct_reasons") or [])


def test_tax_exchange_net_equals_gross_ok() -> None:
    ctx = InputContext(
        doc_type_code="invoice",
        extracted_features={
            "invoice_nr": "R-2",
            "invoice_date": "2026-01-15",
            "value_gross_euro": "1000.00",
            "value_net_euro": "1000.00",
            "value_vat_euro": "0.00",
            "tax_exchange": True,
        },
    )
    decision = evaluate_invoice_correct(ctx, db=None)
    assert decision.accepted_fields.get("invoice_correct") is True


def test_normalize_tax_id() -> None:
    assert normalize_tax_id("DE 123 456 789") == "DE123456789"


def main() -> None:
    test_amount_inconsistent()
    test_tax_exchange_net_equals_gross_ok()
    test_normalize_tax_id()
    print("smoke_invoice_correct_bool: OK")


if __name__ == "__main__":
    main()
