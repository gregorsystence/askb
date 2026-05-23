"""Purchase order document type Bool/Heuristik matcher."""
from __future__ import annotations

import re
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_value_buzzword import DocumentValueBuzzword
from app.services.matchers.types import Decision, InputContext

_ORDER_LABELS = (
    "bestellung",
    "bestellnummer",
    "bestell-nr",
    "bestell nr",
    "purchase order",
    "order number",
    "order no",
    "po number",
    "po nr",
    "auftrag",
    "positionsliste",
    "artikel",
    "menge",
    "stück",
)
_ORDER_NR_PATTERN = re.compile(
    r"(?:bestell(?:nummer|nr\.?|[-\s]?nr)|purchase\s+order|order(?:\s+number|\s+no\.?)?|po(?:\s+number|\s+nr\.?)?)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
    re.IGNORECASE,
)
_DATE_PATTERN = re.compile(r"\b(\d{2})[./-](\d{2})[./-](\d{4})\b")
_POSITION_PATTERN = re.compile(
    r"\b(?:menge|quantity|stück|pos\.|artikel|positionsliste|line item)\b",
    re.IGNORECASE,
)
_INVOICE_GUARD_PATTERN = re.compile(
    r"\b(?:netto|brutto|mwst|ust|vat|rechnungsbetrag|rechnungsnummer)\b",
    re.IGNORECASE,
)
_ACCOUNT_GUARD_PATTERN = re.compile(
    r"\b(?:kontoauszug|bank statement|kontoumsätze|soll|haben|saldo)\b",
    re.IGNORECASE,
)
_IBAN_PATTERN = re.compile(
    r"\b([A-Z]{2}\s?[0-9]{2}(?:\s?[A-Z0-9]){11,30})\b",
    re.IGNORECASE,
)


def _has_text(ctx: InputContext) -> bool:
    body = (ctx.text_german or ctx.text_original or "").strip()
    return len(body) > 0


def _label_in_text(text: str, labels: tuple[str, ...]) -> str | None:
    lower = text.lower()
    for label in labels:
        if label in lower:
            return label
    return None


def _parse_order_date(text: str) -> date | None:
    match = _DATE_PATTERN.search(text)
    if not match:
        return None
    day, month, year = match.groups()
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def _load_order_nr_patterns(db: Session | None) -> list[re.Pattern[str]]:
    if db is None:
        return [_ORDER_NR_PATTERN]
    rows = db.execute(
        select(DocumentValueBuzzword.pattern).where(
            DocumentValueBuzzword.deleted_at.is_(None),
            DocumentValueBuzzword.field_key == "order_number",
            DocumentValueBuzzword.is_active.is_(True),
            DocumentValueBuzzword.is_regex.is_(True),
        ).order_by(DocumentValueBuzzword.priority.desc())
    ).scalars().all()
    patterns = [_ORDER_NR_PATTERN]
    for raw in rows:
        try:
            patterns.append(re.compile(str(raw), re.IGNORECASE))
        except re.error:
            continue
    return patterns


def evaluate(ctx: InputContext, *, db: Session | None = None) -> Decision:
    decision = Decision(doc_type_code=ctx.doc_type_code or "purchase_order")
    text = ctx.text_german or ctx.text_original or ""
    has_text = _has_text(ctx)
    decision.add_node(
        name="text_available",
        value=has_text,
        reason_code="text_available_ok" if has_text else "text_missing",
        confidence=1.0 if has_text else 0.0,
    )

    type_hit = _label_in_text(text, _ORDER_LABELS)
    decision.add_node(
        name="order_type_detected",
        value=bool(type_hit),
        reason_code="order_label_match" if type_hit else "order_label_missing",
        confidence=0.75 if type_hit else 0.0,
        detail=type_hit,
    )

    order_number = None
    for pattern in _load_order_nr_patterns(db):
        nr_match = pattern.search(text)
        if nr_match:
            order_number = nr_match.group(1).strip() if nr_match.lastindex else nr_match.group(0).strip()
            break
    decision.add_node(
        name="order_number_detected",
        value=bool(order_number),
        reason_code="order_number_pattern_match" if order_number else "order_number_missing",
        confidence=0.7 if order_number else 0.0,
        detail=order_number,
    )
    if order_number:
        decision.accepted_fields["order_number"] = order_number

    position_hit = bool(_POSITION_PATTERN.search(text))
    decision.add_node(
        name="order_position_list_detected",
        value=position_hit,
        reason_code="order_position_list_match" if position_hit else "order_position_list_missing",
        confidence=0.6 if position_hit else 0.0,
    )

    invoice_guard = bool(_INVOICE_GUARD_PATTERN.search(text))
    decision.add_node(
        name="order_negative_invoice_guard",
        value=not invoice_guard,
        reason_code="order_invoice_guard_clear" if not invoice_guard else "order_invoice_guard_hit",
        confidence=0.0 if invoice_guard else 0.5,
    )

    account_guard = bool(_ACCOUNT_GUARD_PATTERN.search(text)) or bool(_IBAN_PATTERN.search(text))
    decision.add_node(
        name="order_negative_account_guard",
        value=not account_guard,
        reason_code="order_account_guard_clear" if not account_guard else "order_account_guard_hit",
        confidence=0.0 if account_guard else 0.5,
    )

    order_date = _parse_order_date(text)
    decision.add_node(
        name="order_date_detected",
        value=order_date is not None,
        reason_code="order_date_pattern_match" if order_date else "order_date_missing",
        confidence=0.55 if order_date else 0.0,
        detail=order_date.isoformat() if order_date else None,
    )
    if order_date is not None:
        decision.accepted_fields["order_date"] = order_date.isoformat()

    if not order_number:
        decision.required_missing.append("order_number")

    return decision


def validate_decision(decision: Decision, *, doc_type_code: str | None = None) -> tuple[Decision, list[str]]:
    from app.services.matchers.heuristic_engine import FieldEngine

    return FieldEngine.validate_decision(decision, doc_type_code=str(doc_type_code or decision.doc_type_code or ""))


__all__ = ["evaluate", "validate_decision"]
