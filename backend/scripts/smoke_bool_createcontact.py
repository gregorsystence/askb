#!/usr/bin/env python3
"""Smoke tests for bool_createcontact name parsing."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.matchers.bool_createcontact import evaluate_contact_prefill, parse_name_from_email


def main() -> int:
    first, last = parse_name_from_email("max.muster@firma.de")
    if first != "Max" or last != "Muster":
        print(f"FAIL parse_name_from_email: {first} {last}")
        return 1
    decision = evaluate_contact_prefill(
        contact_kind="kundenkontakt",
        sender_email="anna.kowalska@example.pl",
        sender_name="",
    )
    if decision.accepted_fields.get("last_name") != "Kowalska":
        print("FAIL evaluate_contact_prefill last_name")
        return 1
    print("smoke_bool_createcontact: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
