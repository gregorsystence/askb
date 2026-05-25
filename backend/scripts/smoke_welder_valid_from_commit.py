#!/usr/bin/env python3
"""Smoke: welder pass filename date maps to valid_from in subscheine_bool."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.matchers.route import evaluate_for_doctype
from app.services.matchers.types import InputContext


def main() -> int:
    ctx = InputContext(
        doc_type_code="welder_pass",
        text_original="Świadectwo spawacza\nWażne do: 2027-07-15",
        text_german="Schweisserpass\nGültig bis: 2027-07-15",
        attachment_filename="2027-07-15_schweisserpass_nyk.pdf",
    )
    decision = evaluate_for_doctype(ctx)
    valid_from = decision.accepted_fields.get("valid_from")
    assert valid_from == "2027-07-15", f"expected valid_from from filename, got {valid_from!r}"
    print(f"smoke_welder_valid_from_commit: valid_from={valid_from}")
    print("smoke_welder_valid_from_commit: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
