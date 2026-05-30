"""Smoke: Polish 'rachunek' is recognized as an invoice, with A1/bank hard-exclusion.

  1) A 'rachunek' bill with invoice number + amounts classifies as an invoice.
  2) A 'rachunek' filename triggers the invoice filename signal.
  3) An A1 document mentioning 'na własny rachunek' is NOT treated as an invoice.
  4) A bank-account line ('numer rachunku') is NOT treated as an invoice.

Run: PYTHONPATH=/root/askb/backend python backend/scripts/stage1_rachunek_invoice_smoke.py
"""

from __future__ import annotations

import sys

from app.services.matchers.classification_arbitrator import (
    _has_rachunek_invoice_label,
    arbitrate_doc_type_signals,
)
from app.services.matchers.classification_validate import _looks_like_invoice_document

INVOICE_CODES = {"subcontractor_invoice", "supplier_invoice", "ausgangsrechnung", "invoice_incoming"}


def main() -> int:
    failures: list[str] = []

    rachunek_invoice = (
        "RACHUNEK nr 1/2026\n"
        "Sprzedawca: GÓRECKI I S-KA\nNabywca: ASKB\nNIP: 6130005036\n"
        "Netto 1000,00 VAT 230,00 Brutto 1230,00 razem do zapłaty 1230,00\n"
        "Data: 16.01.2026"
    )
    code, _ = arbitrate_doc_type_signals(document_text=rachunek_invoice, mail_direction="received")
    if code not in INVOICE_CODES:
        failures.append(f"1) rachunek bill not invoice: got {code!r}")

    code2, reasons2 = arbitrate_doc_type_signals(
        attachment_names=["rachunek_1_2026_16-01-2026.pdf"],
        document_text="Netto 1000,00 Brutto 1230,00 razem 1230,00 nip 6130005036",
        mail_direction="received",
    )
    if code2 not in INVOICE_CODES:
        failures.append(f"2) rachunek filename not invoice: got {code2!r} reasons={reasons2}")

    a1_text = (
        "ZAŚWIADCZENIE A1\nosoba prowadząca działalność na własny rachunek\n"
        "delegowanie pracownika ustawodawstwo właściwe"
    )
    if _looks_like_invoice_document(a1_text):
        failures.append("3) A1 'na własny rachunek' wrongly looks like invoice")
    if _has_rachunek_invoice_label(a1_text.lower()):
        failures.append("3b) A1 'na własny rachunek' wrongly passes rachunek label")

    bank_text = "Numer rachunku bankowego: PL61109010140000071219812874\nrachunek bankowy mBank"
    if _has_rachunek_invoice_label(bank_text.lower()):
        failures.append("4) bank-account 'numer rachunku' wrongly passes rachunek label")

    if failures:
        print("SMOKE FAIL:")
        for f in failures:
            print("  -", f)
        return 1
    print("SMOKE OK: rachunek invoice recognized; A1/bank hard-exclusion holds")
    return 0


if __name__ == "__main__":
    sys.exit(main())
