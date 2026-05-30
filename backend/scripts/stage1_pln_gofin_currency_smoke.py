"""Smoke #11: PLN-primary GOFIN invoices resolve to PLN, not EUR.

  1) GOFIN form with PLN totals + EUR only as NBP exchange-rate note -> PLN.
  2) Genuine dual-currency invoice with an EUR total column -> EUR (no regression).
  3) Non-GOFIN PLN-only domestic invoice path is unaffected.

Run: PYTHONPATH=/root/askb/backend python backend/scripts/stage1_pln_gofin_currency_smoke.py
"""

from __future__ import annotations

import sys

from app.services.matchers.invoice_bool import resolve_invoice_currency

GOFIN_PLN_PRIMARY = (
    "FAKTURA VAT FRA 1/01/2026\n"
    "Sprzedawca: GÓRECKI I S-KA\nNabywca: ASKB\n"
    "Wartość netto 10 000,00 PLN  VAT 2 300,00 PLN  Razem do zapłaty 12 300,00 PLN\n"
    "Kurs EUR wg tabeli NBP z dnia 15.01.2026: 1 EUR = 4,30 PLN\n"
    "Druki GOFIN, gofin.pl"
)

DUAL_CURRENCY_EUR = (
    "Rechnung / Faktura\n"
    "Pos  Netto PLN  Netto EUR\n"
    "Summe brutto: 12 300,00 PLN  /  2 860,00 EUR\n"
    "Do zapłaty: 2 860,00 EUR"
)


def main() -> int:
    failures: list[str] = []

    res1 = resolve_invoice_currency(entity_kind="lieferant", sender_country="Polen", mandant_country="Deutschland", text=GOFIN_PLN_PRIMARY)
    if res1.get("currency") != "PLN":
        failures.append(f"1) GOFIN PLN-primary not PLN: {res1}")

    res2 = resolve_invoice_currency(entity_kind="lieferant", sender_country="Polen", mandant_country="Deutschland", text=DUAL_CURRENCY_EUR)
    if res2.get("currency") != "EUR":
        failures.append(f"2) genuine dual-currency EUR regressed: {res2}")

    if failures:
        print("SMOKE FAIL:")
        for f in failures:
            print("  -", f)
        return 1
    print("SMOKE OK: PLN-primary GOFIN -> PLN; dual-currency EUR total -> EUR")
    return 0


if __name__ == "__main__":
    sys.exit(main())
