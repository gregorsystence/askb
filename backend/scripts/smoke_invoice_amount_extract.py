#!/usr/bin/env python3
"""Smoke checks for invoice amount extraction (date exclusion + EUR integers)."""
from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.invoice_amount_extract import (  # noqa: E402
    extract_best_invoice_amount,
    extract_invoice_amount_breakdown,
    is_amount_match_excluded,
    iter_invoice_amount_candidates,
)
from app.services.money_parse import parse_money_decimal  # noqa: E402


def _check_date_exclusion() -> None:
    blob = "Rechnungsdatum 30.01.2026 Gesamt 2450 EUR"
    amount = extract_best_invoice_amount(blob)
    assert amount == "2450.00", f"expected 2450.00, got {amount}"
    breakdown = extract_invoice_amount_breakdown(blob)
    assert breakdown.get("gross") == "2450.00", breakdown
    print("date_exclusion_ok:", amount)


def _check_date_only_no_amount() -> None:
    blob = "Rechnungsdatum 30.01.2026"
    amount = extract_best_invoice_amount(blob)
    assert amount is None, f"expected None, got {amount}"
    print("date_only_ok")


def _check_decimal_formats() -> None:
    assert extract_best_invoice_amount("Summe 34.560,00 €") == "34560.00"
    assert extract_best_invoice_amount("Zu zahlen 6.289,00 EUR") == "6289.00"
    print("decimal_formats_ok")


def _check_breakdown_regression() -> None:
    """Regression: gross extraction prefers total keywords over isolated decimals."""
    blob = "Rechnungsdatum 30.01.2026 Zu zahlen 6.289,00 EUR"
    breakdown = extract_invoice_amount_breakdown(blob)
    assert breakdown.get("gross") == "6289.00", breakdown
    print("breakdown_regression_ok")


def _check_is_amount_match_excluded_direct() -> None:
    import re

    pattern = re.compile(r"(?<!\d)(\d{1,3}(?:[.\s']\d{3})*[.,]\d{2}|\d+[.,]\d{2})(?!\d)")
    blob = "30.01.2026"
    match = pattern.search(blob)
    assert match is not None
    dec = parse_money_decimal(match.group(1))
    assert dec is not None
    assert is_amount_match_excluded(blob, match, dec=dec) is True
    print("exclude_direct_ok")


def main() -> int:
    _check_date_exclusion()
    _check_date_only_no_amount()
    _check_decimal_formats()
    _check_breakdown_regression()
    _check_is_amount_match_excluded_direct()
    print("ALL_INVOICE_AMOUNT_SMOKE_CHECKS_PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
