#!/usr/bin/env python3
"""Smoke: rejected A1 candidate must not return via fallback path."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.matchers.email_bool import arbitrate_attachment_classification


def main() -> int:
    # No explicit invoice label tokens on purpose: this exercises the "base fallback" path.
    # Structural invoice markers (13b + amount cluster + address/tax context) must still reject A1.
    structural_invoice_blob = (
        "Leistungsnachweis Projekt Dresden Heidestraße 24a 06901 Kemberg "
        "Netto 1000,00 EUR USt 190,00 EUR Brutto 1190,00 EUR "
        "Steuerschuldnerschaft nach § 13b UStG Auftraggeber ASKB Anlagenservice"
    )
    winner, reason, flags = arbitrate_attachment_classification(
        subject="Projektunterlagen",
        sender="office@example.com",
        attachment_names=["dokument.pdf"],
        document_text=structural_invoice_blob,
        heuristic_code="a1",
        llm_code=None,
        llm_confidence=0.0,
        llm_alternatives=[],
        mail_direction="received",
        mail_classification=None,
        entity_kind="lieferant",
    )
    if winner in {"a1", "a1_certificate"}:
        print(f"FAIL: fallback returned rejected A1 winner={winner!r} reason={reason!r} flags={flags}")
        return 1
    if "validated_linear" not in str(reason):
        print(f"FAIL: expected validated-linear winner after A1 rejection, got reason={reason!r} flags={flags}")
        return 1
    print("OK: rejected A1 candidate no longer reappears via fallback")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
