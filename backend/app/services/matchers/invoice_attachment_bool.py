"""Rechnungsanhang (invoice attachment) Bool/heuristic matcher."""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from app.services.matchers.types import Decision, InputContext
from app.services.money_parse import parse_money_decimal

_INVOICE_NR_PATTERN = re.compile(
    r"anhang\s+zur\s+rechnung\s+([0-9]{1,4}-[0-9]{2}-[0-9]{2,4})",
    re.IGNORECASE,
)
_BESTELL_PATTERN = re.compile(r"bestellnummer\s*:?\s*([0-9]{4,})", re.IGNORECASE)
_PROJEKT_PATTERN = re.compile(r"projektnummer\s*:?\s*([0-9]{4,}(?:-[0-9]{1,4})?)", re.IGNORECASE)
_KOSTENART_PATTERN = re.compile(r"kostenart\s*:?\s*([0-9]{2,6})", re.IGNORECASE)
_NET_TOTAL_PATTERN = re.compile(
    r"gesamtbetrag\s+netto[\s\S]{0,40}?([0-9]{1,3}(?:[.\s][0-9]{3})*,[0-9]{2})",
    re.IGNORECASE,
)
_LINE_ROW_PATTERN = re.compile(
    r"^([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ\s.'-]{2,40}?)\s+([0-9]{6,})\s+([0-9]{1,3}(?:[.\s][0-9]{3})*,[0-9]{2})\s+([0-9]{1,3}(?:[.\s][0-9]{3})*,[0-9]{2})\s+([0-9/]+)\s+([0-9]{1,3}(?:[.\s][0-9]{3})*,[0-9]{2})\s*€?\s*$",
    re.MULTILINE,
)


def _normalize_multiline_values(text: str) -> str:
    lines = [ln.strip() for ln in str(text or "").splitlines()]
    out: list[str] = []
    pending_label: str | None = None
    for line in lines:
        if not line:
            continue
        low = line.lower().rstrip(":")
        if low in {"bestellnummer", "projektnummer", "kostenart"}:
            pending_label = low
            continue
        if pending_label == "bestellnummer" and re.fullmatch(r"[0-9]{4,}", line):
            out.append(f"Bestellnummer: {line}")
            pending_label = None
            continue
        if pending_label == "projektnummer" and re.search(r"[0-9]", line):
            out.append(f"Projektnummer: {line}")
            pending_label = None
            continue
        if pending_label == "kostenart" and re.fullmatch(r"[0-9]{2,6}", line):
            out.append(f"Kostenart: {line}")
            pending_label = None
            continue
        out.append(line)
        pending_label = None
    return "\n".join(out)


def _parse_euro(value: str | None) -> Decimal | None:
    return parse_money_decimal(str(value or "").replace(" ", "").replace(".", ""))


_HEADER_WORDS = frozenset(
    {"mitarbeiter", "bestellung", "stunden", "stundensatz", "kw", "summe", "gesamtbetrag", "netto"}
)


def _extract_header_fields(normalized: str) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    invoice_match = _INVOICE_NR_PATTERN.search(normalized)
    if invoice_match:
        fields["invoice_nr"] = invoice_match.group(1).strip()

    labeled = {
        "bestellnummer": _BESTELL_PATTERN.search(normalized),
        "projektnummer": _PROJEKT_PATTERN.search(normalized),
        "kostenart": _KOSTENART_PATTERN.search(normalized),
    }
    for key, match in labeled.items():
        if match:
            fields[key] = match.group(1).strip()

    if all(key in fields for key in ("bestellnummer", "projektnummer", "kostenart")):
        return fields

    lines = [ln.strip() for ln in normalized.splitlines() if ln.strip()]
    for idx, line in enumerate(lines):
        if not re.search(r"anhang\s+zur\s+rechnung", line, re.IGNORECASE):
            continue
        block = lines[idx + 1 : idx + 4]
        if len(block) < 3:
            break
        if "bestellnummer" not in fields and re.fullmatch(r"[0-9]{6,}", block[0]):
            fields["bestellnummer"] = block[0]
        if "projektnummer" not in fields and re.search(r"[0-9]-[0-9]", block[1]):
            fields["projektnummer"] = block[1]
        if "kostenart" not in fields and re.fullmatch(r"[0-9]{2,6}", block[2]):
            fields["kostenart"] = block[2]
        break
    return fields


def _extract_line_items_from_blocks(normalized: str) -> list[dict[str, Any]]:
    lines = [ln.strip() for ln in normalized.splitlines() if ln.strip()]
    items: list[dict[str, Any]] = []
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        low = line.lower()
        if low in _HEADER_WORDS or "gesamtbetrag" in low:
            idx += 1
            continue
        if idx + 5 >= len(lines):
            break
        name, bestell, hours, rate, kw, amount = lines[idx : idx + 6]
        if (
            re.fullmatch(r"[0-9]{6,}", bestell)
            and re.search(r",", hours)
            and re.search(r",", rate)
            and ("€" in amount or re.search(r"[0-9],", amount))
        ):
            amount_dec = _parse_euro(amount)
            hours_dec = _parse_euro(hours)
            rate_dec = _parse_euro(rate)
            items.append(
                {
                    "employee_name": name.strip(),
                    "bestellnummer": bestell.strip(),
                    "hours": str(hours_dec.quantize(Decimal("0.01"))) if hours_dec is not None else hours.strip(),
                    "hourly_rate": str(rate_dec.quantize(Decimal("0.01"))) if rate_dec is not None else rate.strip(),
                    "calendar_week": kw.strip(),
                    "amount_net": str(amount_dec.quantize(Decimal("0.01"))) if amount_dec is not None else amount.strip(),
                }
            )
            idx += 6
            continue
        idx += 1
    return items


def extract_invoice_attachment_fields(text: str) -> dict[str, Any]:
    normalized = _normalize_multiline_values(text)
    fields = _extract_header_fields(normalized)
    net_match = _NET_TOTAL_PATTERN.search(normalized)
    if net_match:
        net_dec = _parse_euro(net_match.group(1))
        if net_dec is not None:
            fields["value_net_euro"] = str(net_dec.quantize(Decimal("0.01")))
            fields["currency"] = "EUR"

    line_items = _extract_line_items_from_blocks(normalized)
    if not line_items:
        for match in _LINE_ROW_PATTERN.finditer(normalized):
            amount_dec = _parse_euro(match.group(6))
            hours_dec = _parse_euro(match.group(3))
            rate_dec = _parse_euro(match.group(4))
            line_items.append(
                {
                    "employee_name": match.group(1).strip(),
                    "bestellnummer": match.group(2).strip(),
                    "hours": str(hours_dec.quantize(Decimal("0.01"))) if hours_dec is not None else match.group(3).strip(),
                    "hourly_rate": str(rate_dec.quantize(Decimal("0.01"))) if rate_dec is not None else match.group(4).strip(),
                    "calendar_week": match.group(5).strip(),
                    "amount_net": str(amount_dec.quantize(Decimal("0.01"))) if amount_dec is not None else match.group(6).strip(),
                }
            )
    if line_items:
        fields["line_items"] = line_items
    return fields


def evaluate(ctx: InputContext, *, db: Any = None) -> Decision:
    _ = db
    decision = Decision(doc_type_code=ctx.doc_type_code or "invoice_attachment")
    text = (ctx.text_german or ctx.text_original or "").strip()
    name = str(ctx.attachment_filename or "").lower()
    has_text = bool(text)
    decision.add_node(
        name="text_available",
        value=has_text,
        reason_code="text_available_ok" if has_text else "text_missing",
        confidence=1.0 if has_text else 0.0,
    )
    looks_like_attachment = bool(
        re.search(r"anhang.*rechnung|anhang_rg[-_]?nr", name)
        or re.search(r"anhang\s+zur\s+rechnung", text, re.IGNORECASE)
    )
    decision.add_node(
        name="invoice_attachment_signal",
        value=looks_like_attachment,
        reason_code="invoice_attachment_signal_match" if looks_like_attachment else "invoice_attachment_signal_missing",
        confidence=0.92 if looks_like_attachment else 0.0,
    )
    if not has_text:
        decision.blocking_reasons.append("text_missing")
        decision.required_missing.extend(["invoice_nr", "bestellnummer", "value_net_euro"])
        return decision

    fields = extract_invoice_attachment_fields(text)
    required = ("invoice_nr", "bestellnummer", "projektnummer", "value_net_euro")
    for key in required:
        value = fields.get(key)
        if value is not None and str(value).strip():
            decision.accepted_fields[key] = value
        else:
            decision.required_missing.append(key)

    for optional_key in ("kostenart", "line_items", "currency"):
        if fields.get(optional_key) is not None:
            decision.accepted_fields[optional_key] = fields[optional_key]

    line_items = fields.get("line_items") if isinstance(fields.get("line_items"), list) else []
    net_total = _parse_euro(str(fields.get("value_net_euro") or ""))
    if line_items and net_total is not None:
        line_sum = Decimal("0")
        for row in line_items:
            row_amount = _parse_euro(str(row.get("amount_net") or ""))
            if row_amount is not None:
                line_sum += row_amount
        if abs(line_sum - net_total) > Decimal("0.05"):
            decision.validation_flags.append("line_items_sum_mismatch")
        else:
            decision.add_node(
                name="line_items_sum_matches_net",
                value=True,
                reason_code="line_items_sum_ok",
                confidence=0.9,
            )

    if decision.required_missing:
        decision.blocking_reasons.append("required_fields_missing")
    return decision


__all__ = ["evaluate", "extract_invoice_attachment_fields"]
