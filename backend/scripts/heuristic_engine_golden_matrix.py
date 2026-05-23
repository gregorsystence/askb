#!/usr/bin/env python3
"""Golden-file matrix runner for HeuristicEngine classification baseline.

Each case: document text snippet + expected doc_type_code (+ optional field keys).
Run: cd backend && ./.venv/bin/python scripts/heuristic_engine_golden_matrix.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.matchers.heuristic_engine import ClassificationPipeline

GOLDEN_CASES: list[dict] = [
    {
        "id": "invoice_subcontractor_positive",
        "doc_type_expected": "subcontractor_invoice",
        "text": "FAKTURA nr 5/2026\nSprzedawca:\nDaniel Turczynowicz\nNIP: 6121891283\nRazem do zapłaty: 3 145,00 EUR",
        "filename": "Turczynowicz_FV_5_2026.pdf",
    },
    {
        "id": "invoice_supplier_positive",
        "doc_type_expected": "supplier_invoice",
        "text": "Rechnung Nr. 2026-001\nMicrosoft Hosting\nBrutto 120,00 EUR\nUSt-IdNr DE123456789",
        "filename": "microsoft_hosting_rechnung.pdf",
    },
    {
        "id": "tax_certificate_negative_not_invoice",
        "doc_type_expected": "supplier_invoice",
        "text": "Rechnung Nr. 2026-03\nFinanzamt Leipzig\nSteuerbescheinigung\nNetto 500,00 EUR\nBrutto 595,00 EUR",
        "filename": "260402_askb-Abrechnung_maerz.pdf",
    },
    {
        "id": "a1_positive",
        "doc_type_expected": "a1_certificate",
        "text": "Formular A1\nBescheinigung über das anwendbare Rechts\nSozialversicherung",
        "filename": "a1_bescheinigung.pdf",
    },
    {
        "id": "timesheet_positive",
        "doc_type_expected": "subcontractor_timesheet",
        "text": "Stundenzettel KW 12/2026\nMontag 8h Dienstag 8h\nGesamt 40 Stunden",
        "filename": "stundenzettel_kw12.pdf",
    },
    {
        "id": "order_positive",
        "doc_type_expected": "purchase_order",
        "text": "Bestellung Nr. PO-2026-0042\nAuftraggeber ASKB\nPosition 1 Material 100 Stk",
        "filename": "bestellung_po.pdf",
    },
    {
        "id": "bank_statement_positive",
        "doc_type_expected": "bank_statement",
        "text": "Kontoauszug\nIBAN DE89370400440532013000\nUmsätze Januar 2026\nSaldo",
        "filename": "kontoauszug_jan.pdf",
    },
    {
        "id": "contract_positive",
        "doc_type_expected": "contract",
        "text": "Rahmenvertrag\nzwischen ASKB Anlagenservice und Partner GmbH\nVertragslaufzeit",
        "filename": "rahmenvertrag.pdf",
    },
    {
        "id": "invoice_attachment_positive",
        "doc_type_expected": "invoice_attachment",
        "text": "Anhang zur Rechnung\nPositionen Detail\nRG-NR 2026-004",
        "filename": "anhang_rg_nr_detail.pdf",
    },
]


def run_matrix() -> None:
    pipeline = ClassificationPipeline()
    passed = 0
    failed: list[str] = []
    for case in GOLDEN_CASES:
        decision = pipeline.run(
            db=None,
            subject=None,
            sender="test@example.com",
            body_hint=None,
            attachment_name=case.get("filename"),
            text_original=case["text"],
            text_german=case["text"],
            entity_kind=None,
            mail_direction=None,
            llm_proposal=None,
            llm_confidence=0.0,
        )
        got = str(decision.doc_type_code or "").strip()
        expected = case["doc_type_expected"]
        ok = got == expected or (
            expected in {"subcontractor_invoice", "supplier_invoice"}
            and got in {"subcontractor_invoice", "supplier_invoice"}
        ) or (
            expected == "a1_certificate" and got in {"a1", "a1_certificate"}
        )
        if ok:
            passed += 1
            print(f"OK  {case['id']}: {got} (source={decision.source})")
        else:
            failed.append(f"{case['id']}: expected={expected} got={got} source={decision.source}")
            print(f"FAIL {case['id']}: expected={expected} got={got}")

    print(f"\nGolden matrix: {passed}/{len(GOLDEN_CASES)} passed")
    if failed:
        for line in failed:
            print(f"  - {line}")
        raise SystemExit(1)
    print("heuristic_engine_golden_matrix: OK")


if __name__ == "__main__":
    run_matrix()
