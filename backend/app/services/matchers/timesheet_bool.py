"""Timesheet / Stundenzettel Bool/Heuristik matcher."""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.services.matchers.types import Decision, InputContext
from app.services.money_parse import parse_money_decimal


_TIMESHEET_TYPE_LABELS = (
    "stundenzettel",
    "stundenliste",
    "stundennachweis",
    "stundennachweise",
    "stundenabrechnung",
    "timesheet",
    "karta pracy",
    "wykaz godzin",
)
_PERIOD_LABELS = (
    "zeitraum",
    "abrechnungszeitraum",
    "kalenderwoche",
    "kw",
    "period",
    "okres",
)
_HOURS_LABELS = (
    "stunden",
    "summe stunden",
    "total hours",
    "godziny",
    "razem",
)

_MONTH_YEAR_PATTERN = re.compile(r"\b(0?[1-9]|1[0-2])[./-](\d{4})\b")
_DATE_PATTERN = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b")

_HEADER_ALIASES = {
    "datum": ("datum", "date", "tag", "data"),
    "baustelle": ("baustelle", "projekt", "site", "einsatzort", "objekt"),
    "kommt_zeit": ("kommt", "von", "start", "beginn", "anfang"),
    "geht_zeit": ("geht", "bis", "ende", "end"),
    "abzug_pause": ("pause", "pausenabzug", "abzug"),
    "stunden_arbeitszeit": ("stunden", "arbeitszeit", "hours", "std", "summe"),
    "subunternehmer_name": ("name", "mitarbeiter", "worker", "subunternehmer"),
}


def _has_text(ctx: InputContext) -> bool:
    body = (ctx.text_german or ctx.text_original or "").strip()
    return len(body) > 0


def _label_in_text(text: str, labels: tuple[str, ...]) -> str | None:
    lower = text.lower()
    for label in labels:
        if label in lower:
            return label
    return None


def _parse_date(value: str) -> date | None:
    m = _DATE_PATTERN.search(str(value or ""))
    if not m:
        return None
    dd, mm, yy = m.group(1), m.group(2), m.group(3)
    year = int(yy)
    if year < 100:
        year += 2000
    try:
        return date(year, int(mm), int(dd))
    except ValueError:
        return None


def _header_map(headers: list[str]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for idx, header in enumerate(headers):
        low = str(header or "").strip().lower()
        if not low:
            continue
        for field, aliases in _HEADER_ALIASES.items():
            if any(alias in low for alias in aliases):
                mapping.setdefault(field, idx)
    return mapping


def _extract_lines_from_spreadsheet_preview(preview: dict[str, Any]) -> list[dict[str, Any]]:
    sheets = preview.get("sheets") if isinstance(preview, dict) else None
    if not isinstance(sheets, list) or not sheets:
        return []
    sheet = sheets[0] if isinstance(sheets[0], dict) else {}
    headers = [str(h or "") for h in (sheet.get("headers") or [])]
    rows = sheet.get("rows") if isinstance(sheet.get("rows"), list) else []
    if not headers and rows:
        headers = [str(x or "") for x in rows[0]]
        rows = rows[1:]
    colmap = _header_map(headers)
    if not colmap:
        return []
    lines: list[dict[str, Any]] = []
    for line_no, raw_row in enumerate(rows, start=1):
        if not isinstance(raw_row, list):
            continue
        if not any(str(cell or "").strip() for cell in raw_row):
            continue
        entry: dict[str, Any] = {"line_no": line_no, "extraction_source": "excel_cell", "confidence": 0.65}
        for field, idx in colmap.items():
            if idx >= len(raw_row):
                continue
            value = str(raw_row[idx] or "").strip()
            if not value:
                continue
            if field == "datum":
                parsed = _parse_date(value)
                if parsed:
                    entry[field] = parsed.isoformat()
            elif field in {"abzug_pause", "stunden_arbeitszeit"}:
                dec = parse_money_decimal(value)
                if dec is not None:
                    entry[field] = str(dec.quantize(Decimal("0.01")))
            else:
                entry[field] = value
        if entry.get("datum") or entry.get("stunden_arbeitszeit"):
            lines.append(entry)
    return lines


def evaluate(ctx: InputContext) -> Decision:
    decision = Decision(doc_type_code=ctx.doc_type_code or "timesheet")
    text = ctx.text_german or ctx.text_original or ""
    has_text = _has_text(ctx)
    decision.add_node(
        name="text_available",
        value=has_text,
        reason_code="text_available_ok" if has_text else "text_missing",
        confidence=1.0 if has_text else 0.0,
    )

    type_hit = _label_in_text(text, _TIMESHEET_TYPE_LABELS)
    decision.add_node(
        name="timesheet_type_detected",
        value=bool(type_hit),
        reason_code="timesheet_label_match" if type_hit else "timesheet_label_missing",
        confidence=0.8 if type_hit else 0.0,
        detail=type_hit,
    )

    period_hit = _label_in_text(text, _PERIOD_LABELS) or bool(_MONTH_YEAR_PATTERN.search(text))
    decision.add_node(
        name="timesheet_period_detected",
        value=bool(period_hit),
        reason_code="period_label_or_pattern_match" if period_hit else "period_missing",
        confidence=0.6 if period_hit else 0.0,
    )

    hours_hit = _label_in_text(text, _HOURS_LABELS)
    decision.add_node(
        name="timesheet_hours_detected",
        value=bool(hours_hit),
        reason_code="hours_label_match" if hours_hit else "hours_label_missing",
        confidence=0.5 if hours_hit else 0.0,
        detail=hours_hit,
    )

    features = dict(ctx.extracted_features or {})
    preview = features.get("spreadsheet_preview")
    lines: list[dict[str, Any]] = []
    if isinstance(preview, dict):
        lines = _extract_lines_from_spreadsheet_preview(preview)
    if lines:
        decision.accepted_fields["lines"] = lines
        decision.add_node(
            name="timesheet_lines_extracted",
            value=True,
            reason_code="excel_lines_extracted",
            confidence=0.65,
            detail=str(len(lines)),
        )
    elif has_text:
        decision.required_missing.append("timesheet_lines")

    if not type_hit:
        decision.required_missing.append("timesheet_type")
    if not period_hit:
        decision.required_missing.append("timesheet_period")

    return decision


def validate_decision(decision: Decision, *, doc_type_code: str | None = None) -> tuple[Decision, list[str]]:
    from app.services.matchers.heuristic_engine import FieldEngine

    return FieldEngine.validate_decision(decision, doc_type_code=str(doc_type_code or decision.doc_type_code or ""))


__all__ = ["evaluate", "validate_decision"]
