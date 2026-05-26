#!/usr/bin/env python3
"""Smoke tests for invoice amount heuristics and currency resolution."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.invoice_amount_extract import (
    extract_invoice_amount_breakdown,
    normalize_invoice_amounts,
    reconcile_invoice_amount_fields,
    text_has_both_eur_and_pln,
    text_has_dual_currency_layout,
)
from app.services.matchers.invoice_bool import resolve_invoice_currency


def test_dual_currency_prefers_eur_amounts() -> None:
    text = """
    Wartosc netto / Nettobetrag: 3 420,00 PLN
    Wartosc netto / Nettobetrag: 800,00 EUR
    Wartosc brutto / Bruttobetrag: 800,00 EUR
    """
    assert text_has_both_eur_and_pln(text)
    breakdown = extract_invoice_amount_breakdown(text, preferred_currency="eur")
    assert breakdown.get("gross") == "800.00"


def test_pln_only_invoice() -> None:
    text = "Kwota do zaplaty: 1 234,56 PLN\nNIP: 1234567890\n59-700 Wroclaw"
    cur = resolve_invoice_currency(entity_kind="lieferant", sender_country="Polen", mandant_country="Polen", text=text)
    assert cur["currency"] == "PLN"
    breakdown = extract_invoice_amount_breakdown(text, preferred_currency="pln")
    assert breakdown.get("gross") == "1234.56"


def test_normalize_vat_equals_net() -> None:
    out = normalize_invoice_amounts(
        {
            "value_gross_euro": "119.00",
            "value_net_euro": "100.00",
            "value_vat_euro": "100.00",
        }
    )
    assert out["value_vat_euro"] == "19.00"


def test_normalize_vat_equals_gross_reverse_charge() -> None:
    out = normalize_invoice_amounts(
        {
            "value_gross_euro": "1000.00",
            "value_net_euro": "1000.00",
            "value_vat_euro": "1000.00",
        }
    )
    assert out["value_vat_euro"] == "0.00"
    assert out["tax_exchange"] is True


def test_billing_summary_labeled_amounts() -> None:
    text = """
    Abrechnungszusammenfassung
    Gebühren: 11,70
    Rabatte: 0,00
    Guthaben: 0,00
    MwSt.: 2,22
    Summe: 13,92
    """
    breakdown = extract_invoice_amount_breakdown(text)
    assert breakdown.get("net") == "11.70"
    assert breakdown.get("vat") == "2.22"
    assert breakdown.get("gross") == "13.92"


def test_billing_summary_negative_offsets_ignored() -> None:
    text = """
    Gesamtsumme -11,70
    MwSt -2,22
    Summe -13,92
    Abrechnungszusammenfassung
    Gebühren: 11,70
    MwSt.: 2,22
    Summe: 13,92
    """
    breakdown = extract_invoice_amount_breakdown(text)
    assert breakdown.get("net") == "11.70"
    assert breakdown.get("vat") == "2.22"
    assert breakdown.get("gross") == "13.92"


def test_vat_triangulation_without_labels() -> None:
    text = "Positionen 11,70 2,22 13,92"
    breakdown = extract_invoice_amount_breakdown(text)
    assert breakdown.get("net") == "11.70"
    assert breakdown.get("vat") == "2.22"
    assert breakdown.get("gross") == "13.92"


def test_pln_summary_table_amounts() -> None:
    text = """
    MwSt 23% 1 650,00 379,50 2 029,50
    Insgesamt 1 650,00 379,50 2 029,50
    Gesamtsumme: 2 029,50 PLN
    """
    breakdown = extract_invoice_amount_breakdown(text)
    assert breakdown.get("net") == "1650.00"
    assert breakdown.get("vat") == "379.50"
    assert breakdown.get("gross") == "2029.50"


def test_reverse_charge_forces_net_equals_gross_even_with_wrong_net() -> None:
    text = "Rechnung ohne Umsatzsteuer gemäß § 13b UStG\nGesamtbetrag: 2 204,00 EUR"
    out = reconcile_invoice_amount_fields(
        {
            "value_gross_euro": "2204.00",
            "value_net_euro": "1800.00",
            "value_vat_euro": "404.00",
            "value_vat_percent": "19.00",
            "tax_exchange": False,
        },
        text=text,
    )
    assert out["value_net_euro"] == "2204.00"
    assert out["value_gross_euro"] == "2204.00"
    assert out["value_vat_euro"] == "0.00"
    assert out["tax_exchange"] is True


def test_microsoft_summary_amounts() -> None:
    text = """
    Abrechnungszusammenfassung
    Gebühren: 11,70
    MwSt.: 2,22
    Summe: 13,92
    """
    breakdown = extract_invoice_amount_breakdown(text)
    assert breakdown.get("net") == "11.70"
    assert breakdown.get("vat") == "2.22"
    assert breakdown.get("gross") == "13.92"
    assert breakdown.get("tax_exchange") is False


def test_microsoft_summary_amounts_user_regression() -> None:
    text = """
    Abrechnungszusammenfassung
    Gebühren: 31,75
    Rabatte: 0,00
    Guthaben: 0,00
    MwSt.: 6,03
    Summe: 37,78
    """
    breakdown = extract_invoice_amount_breakdown(text)
    assert breakdown.get("net") == "31.75"
    assert breakdown.get("vat") == "6.03"
    assert breakdown.get("gross") == "37.78"
    out = reconcile_invoice_amount_fields(
        {
            "value_gross_euro": "37.78",
            "value_net_euro": "37.78",
            "value_vat_euro": None,
            "tax_exchange": True,
        },
        currency="EUR",
        text=text,
    )
    assert out["value_net_euro"] == "31.75"
    assert out["value_vat_euro"] == "6.03"
    assert out["value_gross_euro"] == "37.78"
    assert out["tax_exchange"] is False


def test_dual_currency_umowa_pair_prefers_left_eur() -> None:
    text = """
    Cena jedn. netto EURO Wartość EURO Wartość PLN
    1 Für die von mir erbrachten Leistungen szt. 1 2 862,00 2 862,00 12 041,01
    Chemiekabinetten gemäß Vertag Nr 34-2025
    Prace budowalo-instalacyjne przy szafkach chemicznych. Umowa nr 34-2025
    2 862,00 12 041,01
    Razem 2 862,00 2 862,00 12 041,01
    """
    assert text_has_dual_currency_layout(text)
    breakdown = extract_invoice_amount_breakdown(text, preferred_currency="eur")
    assert breakdown.get("gross") == "2862.00", breakdown


def test_euro_only_polish_invoice_02_2026_regression() -> None:
    text = """
    RACHNUNH NR DE/02/2026
    (FAKTURA NR)
    Währung: EURO
    von 3.040,00 EUR netto aus.
    Gesamtbetrag (Razem) 3.040,00
    Offener Betrag 3.040,00 euro (Do zapłaty)
    """
    breakdown = extract_invoice_amount_breakdown(text)
    assert breakdown.get("gross") == "3040.00", breakdown
    assert breakdown.get("net") == "3040.00", breakdown


def test_gofin_implicit_dual_currency_umowa_line() -> None:
    text = """
    Drukowane programem DRUKI GOFIN
    EURO 4,2832 061/A/NBP/2026 30.03.2026 r.
    1 Budowa trasy według Umowy nr 23-2025 szt. 1 4 180,00 4 180,00 17 903,78
    4 180,00 17 903,78
    4180 EURO
    """
    assert text_has_dual_currency_layout(text)
    breakdown = extract_invoice_amount_breakdown(text, preferred_currency="eur")
    assert breakdown.get("gross") == "4180.00", breakdown


def main() -> None:
    test_dual_currency_prefers_eur_amounts()
    test_dual_currency_umowa_pair_prefers_left_eur()
    test_gofin_implicit_dual_currency_umowa_line()
    test_euro_only_polish_invoice_02_2026_regression()
    test_pln_only_invoice()
    test_normalize_vat_equals_net()
    test_normalize_vat_equals_gross_reverse_charge()
    test_billing_summary_labeled_amounts()
    test_billing_summary_negative_offsets_ignored()
    test_vat_triangulation_without_labels()
    test_pln_summary_table_amounts()
    test_reverse_charge_forces_net_equals_gross_even_with_wrong_net()
    test_microsoft_summary_amounts()
    test_microsoft_summary_amounts_user_regression()
    print("invoice_amount_heuristic_smoke_ok")


if __name__ == "__main__":
    main()
