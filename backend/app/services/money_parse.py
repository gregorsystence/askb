"""Shared money parsing for invoice amounts (DE/US formats)."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any


def parse_money_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    text = str(value).strip()
    if not text:
        return None
    cleaned = text.replace("\u00a0", " ")
    cleaned = re.sub(r"(?i)\b(eur|euro|pln|zl|zł)\b", "", cleaned)
    cleaned = cleaned.replace("€", "").replace("'", "").replace(" ", "")
    cleaned = re.sub(r"[^0-9,.\-]", "", cleaned)
    if not cleaned:
        return None

    if "," in cleaned and "." in cleaned:
        last_comma = cleaned.rfind(",")
        last_dot = cleaned.rfind(".")
        if last_comma > last_dot:
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    else:
        cleaned = cleaned.replace(",", ".")

    try:
        return Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None


def normalize_money_string(value: Any) -> str | None:
    dec = parse_money_decimal(value)
    if dec is None:
        return None
    return f"{dec.quantize(Decimal('0.01'))}"
