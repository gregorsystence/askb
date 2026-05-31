#!/usr/bin/env python3
"""No-regression parity after the additive contract arbitrator change.

Asserts the strong-contract gate does NOT pull existing invoice / order /
timesheet / lieferschein signals into the contracts family. Complements the
frozen-baseline gates (heuristic_parity_smoke, heuristic_engine_golden_matrix).

Run from backend/: .venv/bin/python scripts/smoke_contract_classification_parity.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.matchers.classification_arbitrator import arbitrate_doc_type_signals

_CONTRACT_FAMILY = {
    "contract",
    "werkvertrag",
    "rahmenvertrag",
    "nda",
    "contract_amendment",
    "equipmentliste",
    "ehs_terms",
    "agb_subcontractor",
    "workpackage",
}

# (label, filename, text, must_not_be_contract, expected_contains_or_none)
CASES = [
    (
        "supplier_invoice",
        "RG-2026-001.pdf",
        "Rechnung Nr. RE-2026-0001 vom 02.05.2026 Nettobetrag 1.000,00 EUR "
        "zzgl. 19% USt 190,00 EUR Bruttobetrag 1.190,00 EUR",
        True,
        None,
    ),
    (
        "purchase_order",
        "Bestellung_PO.pdf",
        "Bestellung Bestellnummer PO-2026-777 vom 01.04.2026 Liefertermin Position Menge Einzelpreis",
        True,
        None,
    ),
    (
        "timesheet",
        "Stundenzettel_April.pdf",
        "Stundenzettel Monat April Mitarbeiter Datum Stunden Baustelle Summe der Stunden 160",
        True,
        None,
    ),
    (
        "lieferschein",
        "Lieferschein_4711.pdf",
        "Lieferschein Nr. LS-4711 Lieferdatum 03.05.2026 Liefermenge Artikel Position",
        True,
        None,
    ),
    (
        "bank_statement",
        "Kontoauszug.pdf",
        "Kontoauszug IBAN DE12 3456 Saldo alter Kontostand neuer Kontostand Buchung Wertstellung",
        True,
        None,
    ),
]


def main() -> int:
    failures: list[str] = []
    for label, fname, text, must_not_contract, _expected in CASES:
        code, reasons = arbitrate_doc_type_signals(document_text=text, attachment_names=[fname])
        if must_not_contract and code in _CONTRACT_FAMILY:
            failures.append(f"{label}: misclassified into contract family as {code} (reasons={reasons})")

    if failures:
        print("PARITY FAIL:")
        for f in failures:
            print(f"  - {f}")
        return 1

    print(f"smoke_contract_classification_parity_ok ({len(CASES)} non-contract cases stayed non-contract)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
