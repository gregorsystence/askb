"""Timesheet / Stundenzettel Bool/Heuristik matcher (skeleton)."""
from __future__ import annotations

import re

from app.services.matchers.types import Decision, InputContext


_TIMESHEET_TYPE_LABELS = (
    "stundenzettel",
    "stundenliste",
    "stundennachweis",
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


def _has_text(ctx: InputContext) -> bool:
    body = (ctx.text_german or ctx.text_original or "").strip()
    return len(body) > 0


def _label_in_text(text: str, labels: tuple[str, ...]) -> str | None:
    lower = text.lower()
    for label in labels:
        if label in lower:
            return label
    return None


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

    if not type_hit:
        decision.required_missing.append("timesheet_type")
    if not period_hit:
        decision.required_missing.append("timesheet_period")

    return decision


__all__ = ["evaluate"]
