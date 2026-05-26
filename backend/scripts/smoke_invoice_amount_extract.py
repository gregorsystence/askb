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
    extract_total_for_currency,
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


def _check_soloniewicz_faktura_regression() -> None:
    """Regression: PL/DE hybrid invoice with 'Nettobetrag von 9.975 EUR' prose."""
    blob = (
        "Wartość / Gesamtbetrag\n"
        "9 975,00 EUR\n"
        "über den Nettobetrag von 9.975 EUR aus.\n"
        "1 (brak / none) 9 975,00 9 975,00\n"
        "Razem / Gesamtbetrag\n"
        "9 975,00 EUR"
    )
    assert parse_money_decimal("9.975") == Decimal("9975.00")
    breakdown = extract_invoice_amount_breakdown(blob)
    assert breakdown.get("gross") == "9975.00", breakdown
    assert breakdown.get("net") == "9975.00", breakdown
    assert breakdown.get("vat") == "0.00", breakdown
    assert breakdown.get("tax_exchange") is True, breakdown
    from app.services.invoice_amount_extract import reconcile_invoice_amount_fields

    broken = reconcile_invoice_amount_fields(
        {
            "value_gross_euro": "9975.00",
            "value_net_euro": "9.98",
            "value_vat_euro": None,
            "value_vat_percent": "19",
            "tax_exchange": False,
        },
        currency="EUR",
        text=blob,
    )
    assert broken.get("value_net_euro") == "9975.00", broken
    assert broken.get("value_vat_euro") == "0.00", broken
    assert broken.get("value_gross_euro") == "9975.00", broken
    print("soloniewicz_faktura_regression_ok")


def _check_pcl_dual_currency_regression() -> None:
    blob = (
        "Faktura nr 8/2026\n"
        "termin płatności: 31-03-2026 RAZEM EUR 4 180.00 0.00 4 180.00\n"
        "forma: PRZELEW PLN 17 903.78 0.00 17 903.78\n"
        "RAZEM: 4 180.00 EUR\n"
        "DO ZAPŁATY: 4 180.00 EUR"
    )
    breakdown = extract_invoice_amount_breakdown(blob, preferred_currency="eur")
    assert breakdown.get("gross") == "4180.00", breakdown
    assert breakdown.get("net") == "4180.00", breakdown
    assert extract_total_for_currency(blob, "eur") == "4180.00"
    print("pcl_dual_currency_regression_ok")


def _check_gofin_implicit_dual_currency_regression() -> None:
    """GOFIN pixel form: PLN label absent from text, EUR column must win over PLN-side amount."""
    blob = (
        "Drukowane programem DRUKI GOFIN Wydawnictwa Podatkowego GOFIN - www.Druki.Gofin.pl\n"
        "EURO 4,2832 061/A/NBP/2026 30.03.2026 r.\n"
        "1 Budowa trasy i orurowania PVC według Umowy  nr 23-2025 szt. 1 4 180,00 4 180,00 17 903,78\n"
        "4 180,00 17 903,78\n"
        "4180 EURO\n"
        "PODSTAWA ZWOLNIENIA Z VAT : ART 113 PKT 1 USTAWY VAT\n"
    )
    breakdown = extract_invoice_amount_breakdown(blob, preferred_currency="eur")
    assert breakdown.get("gross") == "4180.00", breakdown
    assert breakdown.get("net") == "4180.00", breakdown
    assert extract_total_for_currency(blob, "eur") == "4180.00"
    print("gofin_implicit_dual_currency_regression_ok")


def main() -> int:
    _check_date_exclusion()
    _check_date_only_no_amount()
    _check_decimal_formats()
    _check_breakdown_regression()
    _check_is_amount_match_excluded_direct()
    _check_soloniewicz_faktura_regression()
    _check_pcl_dual_currency_regression()
    _check_gofin_implicit_dual_currency_regression()
    print("ALL_INVOICE_AMOUNT_SMOKE_CHECKS_PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
