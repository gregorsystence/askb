#!/usr/bin/env python3
"""Smoke tests for classification_arbitrator."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.matchers.classification_arbitrator import arbitrate_doc_type_signals


ORDER_SAMPLES = [
    "Bestellung Nr PO-12345\nArtikel Menge Stück\nPos. 1 Schrauben 100",
    "Purchase Order 99881\nLine item quantity 5",
    "Auftrag 2025/77 Positionsliste Artikel",
    "PO Number: AB-441\nMenge 12 Stück",
    "Bestellnummer 55-2025 Artikelliste",
]

BANK_SAMPLES = [
    "Kontoauszug IBAN DE89 3704 0044 0532 0130 00\nSoll Haben Saldo\n01.01.2025 100,00",
    "Bank Statement Account DE89370400440532013000\nTransaction list\n01.02.2025 02.02.2025 03.02.2025",
    "Kontoumsätze Sparkasse IBAN DE12 5001 0517 5407 3249 31\nBuchung Soll Haben",
    "Account statement Commerzbank\nIBAN DE00 1234 5678 9012 3456 78\nSaldo Umsatz",
    "Kontoauszug Januar\nDE89370400440532013000\nDatum Betrag Soll Haben",
]

NEGATIVE = [
    ("Invoice with footer IBAN DE89370400440532013000\nRechnungsnummer INV-1\nNetto 100 Brutto 119", "supplier_invoice"),
    ("Bestellung PO-1 Rechnung Netto Brutto USt", None),
    (
        "Faktura FS 6/2026\nSprzedawca PAW-PLAST\nNabywca ASKB\nVATIN: DE353882328\n"
        "Razem do zapłaty 3 990,00 EUR\nWartość netto 17 067,62 PLN",
        "subcontractor_invoice",
    ),
]


def main() -> int:
    failed = 0
    for idx, sample in enumerate(ORDER_SAMPLES, 1):
        code, _ = arbitrate_doc_type_signals(document_text=sample, heuristic_code="other")
        if code != "purchase_order":
            print(f"FAIL order sample {idx}: got {code}")
            failed += 1
    for idx, sample in enumerate(BANK_SAMPLES, 1):
        code, _ = arbitrate_doc_type_signals(document_text=sample, heuristic_code="other")
        if code != "bank_statement":
            print(f"FAIL bank sample {idx}: got {code}")
            failed += 1
    for idx, (sample, expected) in enumerate(NEGATIVE, 1):
        code, _ = arbitrate_doc_type_signals(document_text=sample, heuristic_code="supplier_invoice")
        if expected and code == "bank_statement":
            print(f"FAIL negative sample {idx}: wrongly bank_statement")
            failed += 1
        if expected and code != expected:
            print(f"FAIL negative sample {idx}: expected {expected}, got {code}")
            failed += 1
    attachment_code, _ = arbitrate_doc_type_signals(
        document_text="Anhang zur Rechnung 116-03-26\nProjektnummer 677017169-300",
        attachment_names=["Anhang_RG-NR_116-03-26.pdf"],
        heuristic_code="supplier_invoice",
    )
    if attachment_code != "invoice_attachment":
        print(f"FAIL invoice attachment sample: got {attachment_code}")
        failed += 1
    if failed:
        print(f"{failed} failures")
        return 1
    print("smoke_classification_arbitrator: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
