"""Smoke: invoice text must not validate as A1.

Run:
  PYTHONPATH=/root/askb/backend python backend/scripts/stage1_invoice_not_a1_smoke.py
"""
from __future__ import annotations

import sys

from app.services.matchers.classification_validate import validate_classification_candidate


def main() -> int:
    invoice_blob = (
        "Kiero_ski_Szymon_RECHNUNG.pdf RECHNUNG Nr. 12/2025 "
        "Sprzedawca: IASP Sp. z o.o. Nabywca: ASKB "
        "Netto 1000,00 VAT 230,00 Brutto 1230,00"
    )
    a1_ok, reasons = validate_classification_candidate("a1", text=invoice_blob)
    if a1_ok is not None:
        print(f"FAIL: invoice-like blob still validates as A1 ({a1_ok!r})")
        return 1
    if "counter_validation:a1_invoice_conflict" not in reasons:
        print(f"FAIL: expected a1_invoice_conflict reason, got {reasons}")
        return 1

    weak_a1_invoice_blob = (
        "rechnung_2026_01.pdf Bitte prüfen A1 "
        "Netto 1200,00 VAT 228,00 Brutto 1428,00 "
        "Rechnungsnummer 7/2026"
    )
    a1_ok_weak, reasons_weak = validate_classification_candidate("a1", text=weak_a1_invoice_blob)
    if a1_ok_weak is not None:
        print(f"FAIL: weak-A1 invoice-like blob still validates as A1 ({a1_ok_weak!r})")
        return 1
    if "counter_validation:a1_missing_strong_marker" not in reasons_weak:
        print(f"FAIL: expected a1_missing_strong_marker reason, got {reasons_weak}")
        return 1
    print("OK: invoice-like text no longer validates as A1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
