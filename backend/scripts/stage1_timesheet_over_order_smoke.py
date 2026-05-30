"""Smoke #8: a Stundennachweis with a Bestellnummer is a timesheet, not a purchase order.

  1) Timesheet labels beat the order signal in the arbitrator.
  2) Entity-aware subtype: kunde -> customer_timesheet, subunternehmer -> subcontractor_timesheet.
  3) A pure order (Bestellung + Bestellnummer, no timesheet labels) still classifies as order.

Run: PYTHONPATH=/root/askb/backend python backend/scripts/stage1_timesheet_over_order_smoke.py
"""

from __future__ import annotations

import sys

from app.services.matchers.classification_arbitrator import arbitrate_doc_type_signals

TIMESHEET_DOC = (
    "STUNDENNACHWEIS ASKB ANLAGENSERVICE\n"
    "Exentec Germany GmbH\n"
    "Projektnummer 6771107168 Bestellnummer 5560-300\n"
    "Name, Vorname Datum Von Bis Netto Stunden Beschreibung\n"
    "Gadzina, Piotr 05.01.2026 07.00 18.00 10,00 KW 2\n"
    "gesamte Stunden: 79,00\nBestaetigung der geleisteten Stunden"
)

ORDER_DOC = (
    "BESTELLUNG / Purchase Order\n"
    "Bestellnummer: 4500012345\n"
    "Positionsliste: Artikel Menge Stueck\n"
    "Lieferdatum 10.02.2026"
)


def main() -> int:
    failures: list[str] = []

    code_sub, reasons_sub = arbitrate_doc_type_signals(
        document_text=TIMESHEET_DOC, entity_kind="subunternehmer", mail_direction="received"
    )
    if code_sub != "subcontractor_timesheet":
        failures.append(f"1) SU timesheet not subcontractor_timesheet: {code_sub!r} {reasons_sub}")

    code_kunde, reasons_kunde = arbitrate_doc_type_signals(
        document_text=TIMESHEET_DOC, entity_kind="kunde", mail_direction="received"
    )
    if code_kunde != "customer_timesheet":
        failures.append(f"2) kunde timesheet not customer_timesheet: {code_kunde!r} {reasons_kunde}")

    code_order, reasons_order = arbitrate_doc_type_signals(
        document_text=ORDER_DOC, entity_kind="lieferant", mail_direction="received"
    )
    if code_order != "purchase_order":
        failures.append(f"3) pure order regressed: {code_order!r} {reasons_order}")

    if failures:
        print("SMOKE FAIL:")
        for f in failures:
            print("  -", f)
        return 1
    print("SMOKE OK: timesheet beats order; entity-aware subtype; pure order intact")
    return 0


if __name__ == "__main__":
    sys.exit(main())
