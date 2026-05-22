#!/usr/bin/env python3
"""Smoke: Hebebühnenschein — kein valid_until in Decision und Commit."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.matchers.subscheine_bool import CERT_TYPES_NO_EXPIRY, evaluate
from app.services.matchers.types import InputContext

SAMPLE = """
Bescheinigung über die sichere Benutzung von Hubarbeitsbühnen
Name: Max Mustermann
Ausgestellt am 12.03.2024
Gültig bis 12.03.2029
Schein-Nr. HB-12345
"""


def main() -> None:
    assert "lift_certificate" in CERT_TYPES_NO_EXPIRY
    decision = evaluate(
        InputContext(
            doc_type_code="lift_platform_license",
            text_german=SAMPLE,
            text_original=SAMPLE,
        )
    )
    assert decision.accepted_fields.get("cert_type") == "lift_certificate"
    assert "valid_until" not in decision.accepted_fields
    assert "expiry_date" not in decision.accepted_fields
    assert "valid_from_or_until" not in decision.required_missing
    expiry_nodes = [n for n in decision.nodes if n.name == "valid_until_detected"]
    assert expiry_nodes and expiry_nodes[0].reason_code == "expiry_not_applicable_lift"
    print("smoke_lift_platform_no_expiry: OK")


if __name__ == "__main__":
    main()
