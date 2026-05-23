#!/usr/bin/env python3
"""Isolated edge-case smokes for HeuristicEngine (Phase 7).

Run: cd backend && ./.venv/bin/python scripts/heuristic_engine_edgecases.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.matchers.heuristic_engine import (
    ClassificationPipeline,
    FieldEngine,
    HeuristicEngine,
    INVOICE_AUTO_FIELDS,
    strip_party_from_extraction,
)

EDGE_CASES: list[dict] = [
    {
        "id": "multirechnung_batch_forward",
        "kind": "classification",
        "text": "Weiterleitung: mehrere Rechnungen im Anhang\nRechnung 1\nRechnung 2",
        "filename": "batch_rechnungen.pdf",
        "expect_codes": {"subcontractor_invoice", "supplier_invoice", "invoice"},
    },
    {
        "id": "reverse_charge_13b",
        "kind": "field_strip",
        "payload": {
            "fields": {
                "invoice_nr": "RG-13B",
                "sender_company": "OCR Company",
                "value_gross_euro": "1200.00",
            }
        },
        "expect_party_stripped": True,
    },
    {
        "id": "tax_vs_invoice_finanzamt",
        "kind": "classification",
        "text": "Rechnung Nr. 2026-03\nFinanzamt Leipzig\nNetto 500 EUR Brutto 595 EUR",
        "filename": "abrechnung_maerz.pdf",
        "expect_code": "supplier_invoice",
    },
    {
        "id": "bilingual_polish_de",
        "kind": "classification",
        "text": "FAKTURA nr 5/2026\nSprzedawca Daniel Turczynowicz\nRazem do zapłaty 3145 EUR",
        "filename": "faktura_pl.pdf",
        "expect_codes": {"subcontractor_invoice", "supplier_invoice"},
    },
    {
        "id": "no_attachment_mail_body",
        "kind": "classification",
        "text": "Guten Tag, anbei die Unterlagen.\nRechnung Nr 2026-99\nBrutto 100 EUR",
        "filename": None,
        "expect_codes": {"subcontractor_invoice", "supplier_invoice", "invoice"},
    },
]


def _run_classification_case(case: dict) -> tuple[bool, str]:
    pipeline = ClassificationPipeline()
    decision = pipeline.run(
        db=None,
        subject=case.get("subject"),
        sender=case.get("sender"),
        body_hint=case.get("text"),
        attachment_name=case.get("filename"),
        text_original=case.get("text"),
        text_german=case.get("text"),
        skip_llm=True,
    )
    code = decision.doc_type_code
    if "expect_code" in case:
        ok = code == case["expect_code"]
        return ok, f"expected={case['expect_code']} got={code}"
    expected = set(case.get("expect_codes") or [])
    ok = code in expected
    return ok, f"expected one of {sorted(expected)} got={code}"


def _run_field_strip_case(case: dict) -> tuple[bool, str]:
    stripped = strip_party_from_extraction(case.get("payload") or {})
    fields = dict(stripped.get("fields") or {})
    has_party = any(k.startswith("sender_") or k.startswith("recipient_") for k in fields)
    ok = not has_party if case.get("expect_party_stripped") else True
    auto_ok = all(k in INVOICE_AUTO_FIELDS for k in fields)
    return ok and auto_ok, f"fields={list(fields.keys())}"


def main() -> int:
    failed: list[str] = []
    for case in EDGE_CASES:
        if case["kind"] == "classification":
            ok, detail = _run_classification_case(case)
        elif case["kind"] == "field_strip":
            ok, detail = _run_field_strip_case(case)
        else:
            ok, detail = False, f"unknown kind {case['kind']}"
        status = "OK" if ok else "FAIL"
        print(f"[{status}] {case['id']}: {detail}")
        if not ok:
            failed.append(case["id"])

    # Invoice auto-field filter smoke
    filtered = FieldEngine.filter_llm_fields(
        {"fields": {"invoice_nr": "X", "sender_company": "Y"}},
        doc_type_code="subcontractor_invoice",
    )
    if "sender_company" in (filtered.get("fields") or {}):
        failed.append("field_engine_party_filter")
        print("[FAIL] field_engine_party_filter: party leaked through filter")
    else:
        print("[OK] field_engine_party_filter")

    if failed:
        print(f"FAILED: {', '.join(failed)}")
        return 1
    print("ALL EDGE CASES PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
