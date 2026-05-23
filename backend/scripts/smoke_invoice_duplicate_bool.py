#!/usr/bin/env python3
"""Smoke tests for invoice_duplicate_bool heuristics."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.matchers.invoice_duplicate_bool import build_group_key, evaluate_duplicate_group


def test_correction_wins_over_original() -> None:
    candidates = [
        {
            "attachment_id": "a1",
            "sender_type": "subunternehmer",
            "sender_reference_id": "11111111-1111-1111-1111-111111111111",
            "invoice_nr": "R-100",
            "received_at": "2026-01-01T10:00:00+00:00",
            "subject": "Rechnung R-100",
            "filename": "rechnung.pdf",
            "text": "Rechnung R-100",
        },
        {
            "attachment_id": "a2",
            "sender_type": "subunternehmer",
            "sender_reference_id": "11111111-1111-1111-1111-111111111111",
            "invoice_nr": "R-100",
            "received_at": "2026-02-01T10:00:00+00:00",
            "subject": "Rechnungskorrektur R-100",
            "filename": "korrektur.pdf",
            "text": "Rechnungskorrektur",
            "value_gross_euro": 5000,
        },
    ]
    decision = evaluate_duplicate_group(candidates)
    assert decision.accepted_fields.get("invoice_resolution_role") == "final_candidate"
    assert decision.accepted_fields.get("final_attachment_id") == "a2"
    assert decision.accepted_fields.get("is_correction") is True


def test_different_subcontractors_no_shared_group_key() -> None:
    k1 = build_group_key(sender_type="subunternehmer", sender_reference_id="aaa", invoice_nr="R-1")
    k2 = build_group_key(sender_type="subunternehmer", sender_reference_id="bbb", invoice_nr="R-1")
    assert k1 != k2


def main() -> None:
    test_correction_wins_over_original()
    test_different_subcontractors_no_shared_group_key()
    print("smoke_invoice_duplicate_bool: OK")


if __name__ == "__main__":
    main()
