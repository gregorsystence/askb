"""ATM / cash withdrawal detection for payment matching (N26 Presentment, DKB ISSUER)."""
from __future__ import annotations

import re
from typing import Any

from app.services.iban_utils import normalize_iban

_ATM_BANK_COUNTERPARTY = re.compile(
    r"(?:"
    r"sparkasse\s+\w+|"
    r"^spk\b|"
    r"spk\s+wb//|"
    r"ostsaechsische\s+spk|"
    r"stadt-?\s*und\s+ksk|"
    r"^issuer$"
    r")",
    re.I,
)
_FREMIDENTGELT_PATTERN = re.compile(r"fremdentgelt", re.I)
_FINANZAMT_PATTERN = re.compile(r"finanzamt", re.I)
_CARD_MERCHANT_BLOCKLIST = re.compile(
    r"(?:revolut|bitpanda|paypal|msft\s*\*|microsoft|whop|patreon|strato|mopla|eventim|"
    r"rewe|edeka|obi\s|media\s+markt|hotel\s+at\s+booking|deutsche\s+post|getraenke|ted[ií])",
    re.I,
)


def _normalize_direction(direction: str | None) -> str | None:
    d = str(direction or "").strip().lower()
    if d in {"outbound", "outgoing", "ausgang"}:
        return "outbound"
    if d in {"inbound", "incoming", "eingang"}:
        return "inbound"
    return None



def is_atm_cash_withdrawal(
    *,
    counterparty_name: str | None,
    counterparty_iban: str | None = None,
    purpose: str | None = None,
    direction: str | None = None,
    bb_payload: dict | None = None,
) -> bool:
    """True when payment is an outbound ATM cash withdrawal (no counterparty IBAN)."""
    if _normalize_direction(direction) != "outbound":
        return False
    if normalize_iban(counterparty_iban):
        return False

    counterparty = str(counterparty_name or "").strip()
    purpose_text = str(purpose or "")
    combined = f"{counterparty} {purpose_text}".strip()

    if _FINANZAMT_PATTERN.search(counterparty):
        return False
    if counterparty and _CARD_MERCHANT_BLOCKLIST.search(counterparty):
        return False

    if _FREMIDENTGELT_PATTERN.search(purpose_text):
        return True
    if counterparty and _ATM_BANK_COUNTERPARTY.search(counterparty):
        return True

    if _ATM_BANK_COUNTERPARTY.search(combined):
        return True
    return False


def atm_detection_context_from_payment_context(ctx: Any) -> dict[str, Any]:
    return {
        "counterparty_name": getattr(ctx, "counterparty_name", None),
        "counterparty_iban": getattr(ctx, "counterparty_iban", None),
        "purpose": getattr(ctx, "purpose", None),
        "direction": getattr(ctx, "direction", None),
        "bb_payload": getattr(ctx, "bb_payload", None),
    }
