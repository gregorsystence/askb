"""Extract purchase-order position lines from order text (isolated helper).

Bestellung position rows look like::

  70 04/26 Montagearbeiten gemäß Werkvertrag 1,00 mon 30.04.2026 199.800,00 EUR 199.800,00 EUR
  50 05/26 Montagearbeiten 300,00 h
  10 02/26 Montagearbeiten gem. Werkvertrag 1,00 ...

Output line dicts use the same keys as ``DocumentOrderLine`` so the commit path
can persist them directly:
  line_no, position, description, quantity, unit, delivery_date,
  unit_price, total_price, raw_text, extraction_source, confidence
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any

from app.services.money_parse import parse_money_decimal

# Position rows start with a short ordinal (10/20/.../80), never a 4+ digit PLZ.
_POS_LINE = re.compile(r"^\s*(\d{1,3})\s+(\S.*\S)\s*$")
# German money: 199.800,00 / 1.234,50 / 38,00
_MONEY = re.compile(r"\b\d{1,3}(?:\.\d{3})*,\d{2}\b")
_DATE = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b")
_QTY_UNIT = re.compile(
    r"\b(\d{1,3}(?:\.\d{3})*,\d{2})\s*(h|std\.?|stunden|mon|monat|stk\.?|stück|st\.?|m|kg|psch|pauschal)\b",
    re.IGNORECASE,
)
_LETTERS = re.compile(r"[A-Za-zÄÖÜäöüß]{3,}")

_EXTRACTION_SOURCE = "order_text"
_CONFIDENCE = Decimal("0.50")


def _parse_date(d: str, m: str, y: str) -> str | None:
    try:
        year = int(y)
        if year < 100:
            year += 2000
        return date(year, int(m), int(d)).isoformat()
    except ValueError:
        return None


def _money_str(token: str) -> str | None:
    dec = parse_money_decimal(token)
    if dec is None:
        return None
    return str(dec.quantize(Decimal("0.01")))


def extract_order_lines_from_text(text: str) -> list[dict[str, Any]]:
    blob = str(text or "")
    if not blob.strip():
        return []
    lines: list[dict[str, Any]] = []
    line_no = 0
    for raw in blob.splitlines():
        line = raw.strip()
        if not line:
            continue
        pos_match = _POS_LINE.match(line)
        if not pos_match:
            continue
        position = pos_match.group(1)
        rest = pos_match.group(2)
        if not _LETTERS.search(rest):
            continue

        date_match = _DATE.search(rest)
        delivery_date = _parse_date(*date_match.groups()) if date_match else None
        qty_match = _QTY_UNIT.search(rest)
        quantity = _money_str(qty_match.group(1)) if qty_match else None
        unit = qty_match.group(2).strip(". ").lower() if qty_match else None

        money_tokens = [m.group(0) for m in _MONEY.finditer(rest)]
        # The quantity money token (e.g. "1,00") is not a price.
        if qty_match:
            money_tokens = [t for t in money_tokens if t != qty_match.group(1)] or money_tokens
        prices = [_money_str(t) for t in money_tokens]
        prices = [p for p in prices if p is not None]
        unit_price = None
        total_price = None
        if len(prices) >= 2:
            unit_price, total_price = prices[-2], prices[-1]
        elif len(prices) == 1:
            total_price = prices[0]

        # A real position row needs a date, a price, or a quantity+unit.
        if not (delivery_date or total_price or quantity):
            continue

        description = rest
        for tok in money_tokens:
            description = description.replace(tok, " ")
        if date_match:
            description = description.replace(date_match.group(0), " ")
        if qty_match:
            description = description.replace(qty_match.group(0), " ")
        description = re.sub(r"\bEUR\b|€", " ", description, flags=re.IGNORECASE)
        description = re.sub(r"\s+", " ", description).strip(" ,;:-")

        line_no += 1
        entry: dict[str, Any] = {
            "line_no": line_no,
            "position": position,
            "extraction_source": _EXTRACTION_SOURCE,
            "confidence": str(_CONFIDENCE),
            "raw_text": line[:500],
        }
        if description:
            entry["description"] = description[:500]
        if quantity:
            entry["quantity"] = quantity
        if unit:
            entry["unit"] = unit
        if delivery_date:
            entry["delivery_date"] = delivery_date
        if unit_price:
            entry["unit_price"] = unit_price
        if total_price:
            entry["total_price"] = total_price
        lines.append(entry)
    return lines


__all__ = ["extract_order_lines_from_text"]
