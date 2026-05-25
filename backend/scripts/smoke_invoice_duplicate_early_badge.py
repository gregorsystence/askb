#!/usr/bin/env python3
"""Smoke: row invoice duplicate summary exposes existing_invoice_id from cached preview."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.email_stage import _extract_row_invoice_duplicate_preview


def main() -> int:
    item = SimpleNamespace(id="item-1", classification_type="subcontractor_invoice")
    att = SimpleNamespace(
        id="att-1",
        extracted_classification="subcontractor_invoice",
        extracted_features={
            "invoice_preview_cached": {
                "invoice_duplicate_preview": {
                    "resolution_role": "final_candidate",
                    "duplicate_group_id": "grp-1",
                    "existing_members": [
                        {
                            "row_id": "inv-existing-1",
                            "invoice_nr": "FV/1/2026",
                            "storage": "documents_invoices",
                        }
                    ],
                }
            },
        },
    )
    summary = _extract_row_invoice_duplicate_preview(item, [att])
    assert summary and summary.get("has_duplicate"), "expected duplicate summary"
    assert summary.get("existing_invoice_id") == "inv-existing-1"
    print(f"smoke_invoice_duplicate_early_badge: {summary}")
    print("smoke_invoice_duplicate_early_badge: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
