#!/usr/bin/env python3
"""Smoke tests for invoice amount heuristics and currency resolution."""
from __future__ import annotations

from app.services.invoice_amount_extract import (
    extract_invoice_amount_breakdown,
    normalize_invoice_amounts,
    text_has_both_eur_and_pln,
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


def main() -> None:
    test_dual_currency_prefers_eur_amounts()
    test_pln_only_invoice()
    test_normalize_vat_equals_net()
    test_normalize_vat_equals_gross_reverse_charge()
    test_billing_summary_labeled_amounts()
    test_billing_summary_negative_offsets_ignored()
    test_vat_triangulation_without_labels()
    test_pln_summary_table_amounts()
    print("invoice_amount_heuristic_smoke_ok")


if __name__ == "__main__":
    main()
