#!/usr/bin/env python3
"""Smoke: invoice preview→commit payload parity and 100% gate (RC1–RC9)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.matchers.commit_invoice import _commit_gate
from app.services.matchers.invoice_bool import evaluate
from app.services.matchers.types import InputContext


KIERONSKI_TEXT = """
Faktura VAT 4/02/2026
Sprzedawca: Kieronski Sp. z o.o.
NIP: 6161572650
Nabywca: Anlagenservice Berlin GmbH
Kwota brutto: 2 053,00 PLN
"""

SYSTENCE_TEXT = """
Rechnung Nr. 26957
Systence IT Solutions
USt-IdNr DE123456789
Anlagenservice Berlin GmbH
Gesamtbetrag: 920,00 EUR
"""

KOWALSKI_CORRECTION_TEXT = """
Korrektur-Rechnung Nr. 99/2026
NIP: 5250007388
Kwota do zaplaty: 0,00 PLN
"""


def _evaluate(text: str, *, doc_type: str = "subcontractor_invoice") -> dict:
    decision = evaluate(
        InputContext(
            doc_type_code=doc_type,
            text_original=text,
            text_german=text,
            attachment_filename="invoice.pdf",
            sender_email="test@example.com",
        )
    )
    return dict(decision.accepted_fields or {})


def test_matcher_extracts_tax_id_and_amounts() -> None:
    k = _evaluate(KIERONSKI_TEXT)
    assert str(k.get("tax_id") or "").strip(), "Kieronski tax_id missing"
    assert k.get("value_gross_euro") or k.get("invoice_nr"), "Kieronski amounts/nr missing"

    s = _evaluate(SYSTENCE_TEXT, doc_type="supplier_invoice")
    assert str(s.get("tax_id") or "").strip() or s.get("invoice_nr"), "Systence core fields missing"


def test_commit_gate_blocks_incomplete() -> None:
    eligible, report = _commit_gate(
        {
            "finalize_contract": {"finalize_contract_complete": False, "blocking_reasons": ["required_fields_missing"]},
            "required_missing": ["tax_id", "recipient_company"],
            "validation_flags": [],
        }
    )
    assert not eligible
    assert report.get("missing_for_100_percent")


def test_commit_gate_allows_complete() -> None:
    eligible, report = _commit_gate(
        {
            "finalize_contract": {"finalize_contract_complete": True, "blocking_reasons": []},
            "required_missing": [],
            "validation_flags": [],
            "mandant_match": {"mandant_id": "00000000-0000-0000-0000-000000000001"},
        }
    )
    assert eligible
    assert report.get("edge_case_code") == "standard_path_complete"


def test_correction_zero_eur_is_valid_amount() -> None:
    fields = _evaluate(KOWALSKI_CORRECTION_TEXT)
    gross = str(fields.get("value_gross_euro") or fields.get("value_net_euro") or "").strip()
    assert gross in {"0", "0.00", "0,00"} or gross.startswith("0")


def test_takeover_suggestion_no_duplicate_gross_key() -> None:
    source = Path(ROOT / "app/services/email_stage.py").read_text(encoding="utf-8")
    block_start = source.find('"value_gross_euro": gross_out if gross_out is not None else canonical_total')
    assert block_start > 0
    suggestion_fn = source[source.find("def _build_takeover_suggestion"): source.find("def _upsert_documents_email_projection")]
    assert suggestion_fn.count('"value_gross_euro":') == 1, "duplicate value_gross_euro key in suggestion dict"


def test_default_payload_includes_tax_id() -> None:
    source = Path(ROOT / "app/services/email_stage.py").read_text(encoding="utf-8")
    assert '"tax_id": suggestion.get("tax_id")' in source or '"tax_id": suggestion.get("tax_id") or prefill.get("tax_id")' in source


def main() -> int:
    tests = [
        test_matcher_extracts_tax_id_and_amounts,
        test_commit_gate_blocks_incomplete,
        test_commit_gate_allows_complete,
        test_correction_zero_eur_is_valid_amount,
        test_takeover_suggestion_no_duplicate_gross_key,
        test_default_payload_includes_tax_id,
    ]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"OK {fn.__name__}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {fn.__name__}: {exc}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
