#!/usr/bin/env python3
"""Full-text persistence round-trip for contracts (+ re-check orders / timesheets).

Upserts a row with document_text_original (source/PL) + document_text_german (DE)
via the typed-storage payload, reads it back, asserts both columns are non-empty,
then ROLLS BACK (no committed rows). Mirrors the Phase-11 acceptance requirement
"document_text_original PL + document_text_german DE not empty after commit" and
serves as a re-check that orders/timesheets carry the same full-text columns.

Run from backend/: .venv/bin/python scripts/smoke_contract_fulltext_persistence.py
"""
from __future__ import annotations

import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.services import document_typed_storage

PL_TEXT = "Umowa o dzieło — pełna treść w języku polskim (oryginał)."
DE_TEXT = "Werkvertrag — vollständiger Inhalt in deutscher Übersetzung."


def main() -> int:
    failures: list[str] = []
    db = SessionLocal()
    try:
        base = {
            "content_hash": f"smoke-{uuid4().hex}",
            "document_text_original": PL_TEXT,
            "document_text_german": DE_TEXT,
        }

        contract = document_typed_storage.upsert_contract_by_storage_payload(
            db,
            payload={**base, "contract_subtype": "werkvertrag", "contract_number": "WV-SMOKE-1"},
        )
        if not (contract.document_text_original or "").strip():
            failures.append("contract.document_text_original empty")
        if not (contract.document_text_german or "").strip():
            failures.append("contract.document_text_german empty")

        order = document_typed_storage.upsert_order_by_storage_payload(
            db,
            payload={**base, "content_hash": f"smoke-{uuid4().hex}", "order_number": "PO-SMOKE-1"},
        )
        if not (order.document_text_original or "").strip():
            failures.append("order.document_text_original empty")
        if not (order.document_text_german or "").strip():
            failures.append("order.document_text_german empty")

        timesheet = document_typed_storage.upsert_timesheet_by_storage_payload(
            db,
            payload={**base, "content_hash": f"smoke-{uuid4().hex}"},
        )
        if not (timesheet.document_text_original or "").strip():
            failures.append("timesheet.document_text_original empty")
        if not (timesheet.document_text_german or "").strip():
            failures.append("timesheet.document_text_german empty")
    finally:
        db.rollback()
        db.close()

    if failures:
        print("FULLTEXT PERSISTENCE FAIL:")
        for f in failures:
            print(f"  - {f}")
        return 1

    print("smoke_contract_fulltext_persistence_ok (contract/order/timesheet DE+original persisted, rolled back)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
