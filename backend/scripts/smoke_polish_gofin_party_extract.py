#!/usr/bin/env python3
"""Smoke: GOFIN dual-block party extraction without Sprzedawca/Nabywca labels."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.email_stage import _extract_invoice_party_fields, _extract_polish_dual_block_parties

GOFIN_DUAL_BLOCK = """
Druki GOFIN
Programmversion 1.0
Bartosz Nejman
ul. Przykładowa 12
41-500 Chorzów
Tel. 123456789 NIP 1234567890
IASP Sp. z o.o.
ul. Fabryczna 1
41-500 Chorzów
FV/2026/004
01.02.2026
Razem do zapłaty 1 500,00 PLN
"""


def test_polish_dual_block() -> None:
    parties = _extract_polish_dual_block_parties(GOFIN_DUAL_BLOCK)
    assert parties.get("sender_company"), parties
    assert "Nejman" in str(parties.get("sender_company"))
    assert parties.get("recipient_company"), parties
    assert "IASP" in str(parties.get("recipient_company"))


def test_party_fields_integration() -> None:
    parties = _extract_invoice_party_fields(GOFIN_DUAL_BLOCK)
    assert "Nejman" in str(parties.get("sender_company") or "")
    assert "IASP" in str(parties.get("recipient_company") or "")


def main() -> int:
    test_polish_dual_block()
    test_party_fields_integration()
    print("smoke_polish_gofin_party_extract: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
