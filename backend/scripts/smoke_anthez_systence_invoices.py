#!/usr/bin/env python3
"""Smoke: Anthez/Systence invoice PDFs must not classify as tax_certificate."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.matchers.classification_arbitrator import arbitrate_doc_type_signals
from app.services.matchers.classification_validate import validate_classification_candidate

SYSTENCE_ABRECHNUNG = """
Systence – IT Solutions | Gregor Anthes | Weinmeisterstraße 9 | 10178 Berlin
Finanzamt: Berlin Mitte Tiergarten
UST-NR: DE221142725
Rechnung – Firmenworkflows, Buchhaltungssoftware, Vertragsgestaltung
Menge Bezeichnung Einzelpr. in € Gesamtpr. in €
11,5 Leistungsabrechnung im Zeitraum vom 15.03-31.03..2026 berechnete Stunden a 80,00 €
Summe Netto MwSt. Gesamtbetrag
"""

SYSTENCE_WEBDESIGN = """
Gregor Anthes | IBAN – DE29 1005 0000 1066 5189 94 | UST-ID - DE221142725
RECHNUNG „CI-Entwicklung ASKB.pl“
Bezeichnung Einzelpr.in € Gesamtpr.in €
Abgerechnet wird ein Stundensatz von 80,00 € auf 20h Einsatzzeit 1600,00 €
Summe Netto MwSt. Gesamtbetrag
1600,00 € 304,00 €
"""

ANTHEZ_FOTOPRO = """
Anthez Fotografie
Rechnung Editorial Fotoproduktion
Netto Brutto MwSt Summe
"""


def main() -> int:
    failed = 0

    cases = [
        (
            "260402_askb-Abrechnung_maerz.pdf",
            SYSTENCE_ABRECHNUNG,
            "g.anthes@systence.de",
            "supplier_invoice",
        ),
        (
            "260402_askb_webdesign_editorial_korrektur.pdf",
            SYSTENCE_WEBDESIGN,
            "g.anthes@systence.de",
            "supplier_invoice",
        ),
        (
            "260402_askb_fotoproduktion_editorial.pdf",
            ANTHEZ_FOTOPRO,
            "gregor@anthez.de",
            "supplier_invoice",
        ),
    ]

    for filename, text, sender, expected in cases:
        arb_code, _ = arbitrate_doc_type_signals(
            sender=sender,
            attachment_names=[filename],
            document_text=text,
            heuristic_code="tax_certificate",
        )
        validated, _ = validate_classification_candidate(
            "tax_certificate",
            text=text,
            matched_terms=["finanzamt", "ust-nr"],
        )
        winner = arb_code or validated
        if winner != expected:
            print(f"FAIL {filename}: expected {expected}, got arb={arb_code} validated={validated}")
            failed += 1

    if failed:
        print(f"{failed} failures")
        return 1
    print("smoke_anthez_systence_invoices: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
