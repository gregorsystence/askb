"""Purchase order document type Bool/Heuristik matcher."""
from __future__ import annotations

import json
import re
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_value_buzzword import DocumentValueBuzzword
from app.services.matchers.order_buzzwords import (
    load_literal_buzzwords,
    load_regex_buzzwords,
    order_project_number_patterns,
)
from app.services.matchers.types import Decision, InputContext

_ORDER_LABELS_FALLBACK = (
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
_DE_ORDER_NR_PATTERN = re.compile(r"\b(DE\d{2}-\d{3}-\d{3})\b", re.IGNORECASE)
_DATE_PATTERN = re.compile(r"\b(\d{2})[./-](\d{2})[./-](\d{4})\b")
_SERVICE_PERIOD_PATTERN = re.compile(
    r"leistungszeitraum\s+(\d{2})[./-](\d{2})[./-](\d{4})\s*[-–—]\s*(\d{2})[./-](\d{2})[./-](\d{4})",
    re.IGNORECASE,
)
_CONTRACT_NR_PATTERN = re.compile(
    r"vertragsnummer\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{1,})",
    re.IGNORECASE,
)
_PROJECT_NR_FALLBACK_PATTERN = re.compile(
    r"projekt[-\s]?nr\.?\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
    re.IGNORECASE,
)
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


def _label_in_text(text: str, labels: tuple[str, ...] | list[str]) -> str | None:
    lower = text.lower()
    for label in labels:
        token = str(label or "").strip().lower()
        if token and token in lower:
            return token
    return None


def _parse_date_groups(day: str, month: str, year: str) -> date | None:
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def _parse_order_date(text: str, db: Session | None) -> date | None:
    footer_match = re.search(
        r"bestellnummer\s+[A-Z0-9][A-Z0-9/.\-]+\s*\n?\s*datum\s+(\d{2})[./-](\d{2})[./-](\d{4})",
        text,
        re.IGNORECASE,
    )
    if footer_match:
        parsed = _parse_date_groups(*footer_match.groups())
        if parsed:
            return parsed
    label_match = re.search(
        r"datum\s+(\d{2})[./-](\d{2})[./-](\d{4})",
        text,
        re.IGNORECASE,
    )
    if label_match:
        return _parse_date_groups(*label_match.groups())
    generic = _DATE_PATTERN.search(text)
    if generic:
        return _parse_date_groups(*generic.groups())
    return None


def _load_order_nr_patterns(db: Session | None) -> list[re.Pattern[str]]:
    patterns: list[re.Pattern[str]] = [_ORDER_NR_PATTERN, _DE_ORDER_NR_PATTERN]
    patterns.extend(load_regex_buzzwords(db, "order_number"))
    if db is not None:
        rows = db.execute(
            select(DocumentValueBuzzword.pattern).where(
                DocumentValueBuzzword.deleted_at.is_(None),
                DocumentValueBuzzword.field_key == "order_number",
                DocumentValueBuzzword.is_active.is_(True),
                DocumentValueBuzzword.is_regex.is_(True),
            ).order_by(DocumentValueBuzzword.priority.desc())
        ).scalars().all()
        for raw in rows:
            try:
                patterns.append(re.compile(str(raw), re.IGNORECASE))
            except re.error:
                continue
    deduped: list[re.Pattern[str]] = []
    seen: set[str] = set()
    for pattern in patterns:
        key = pattern.pattern
        if key in seen:
            continue
        seen.add(key)
        deduped.append(pattern)
    return deduped


def _order_type_labels(db: Session | None) -> list[str]:
    labels = load_literal_buzzwords(db, "order_delivery_section", fallback=())
    labels.extend(load_literal_buzzwords(db, "order_service_period", fallback=()))
    labels.extend(load_literal_buzzwords(db, "order_su_header", fallback=()))
    if not labels:
        return list(_ORDER_LABELS_FALLBACK)
    return list(dict.fromkeys([*labels, *_ORDER_LABELS_FALLBACK]))


def _project_number_from_text(text: str, db: Session | None) -> str | None:
    for pattern in (*order_project_number_patterns(db), _PROJECT_NR_FALLBACK_PATTERN):
        for match in pattern.finditer(text):
            candidate = (match.group(1) if match.lastindex else match.group(0)).strip()
            if candidate and re.search(r"\d", candidate):
                return candidate
    return None


def _contract_number_from_text(text: str, db: Session | None) -> str | None:
    labels = load_literal_buzzwords(db, "order_contract_number", fallback=("vertragsnummer",))
    for label in labels:
        pattern = re.compile(
            rf"{re.escape(label)}\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{{1,}})",
            re.IGNORECASE,
        )
        match = pattern.search(text)
        if match:
            return match.group(1).strip()
    match = _CONTRACT_NR_PATTERN.search(text)
    return match.group(1).strip() if match else None


def _service_period_from_text(text: str, db: Session | None) -> tuple[date | None, date | None]:
    labels = load_literal_buzzwords(db, "order_service_period", fallback=("leistungszeitraum",))
    for label in labels:
        pattern = re.compile(
            rf"{re.escape(label)}\s+(\d{{2}})[./-](\d{{2}})[./-](\d{{4}})\s*[-–—]\s*(\d{{2}})[./-](\d{{2}})[./-](\d{{4}})",
            re.IGNORECASE,
        )
        match = pattern.search(text)
        if match:
            start = _parse_date_groups(match.group(1), match.group(2), match.group(3))
            end = _parse_date_groups(match.group(4), match.group(5), match.group(6))
            return start, end
    match = _SERVICE_PERIOD_PATTERN.search(text)
    if match:
        start = _parse_date_groups(match.group(1), match.group(2), match.group(3))
        end = _parse_date_groups(match.group(4), match.group(5), match.group(6))
        return start, end
    return None, None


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

    type_hit = _label_in_text(text, _order_type_labels(db))
    decision.add_node(
        name="order_type_detected",
        value=bool(type_hit),
        reason_code="order_label_match" if type_hit else "order_label_missing",
        confidence=0.75 if type_hit else 0.0,
        detail=type_hit,
    )

    order_number = None
    for pattern in _load_order_nr_patterns(db):
        for nr_match in pattern.finditer(text):
            candidate = (nr_match.group(1) if nr_match.lastindex else nr_match.group(0)).strip()
            # An order number must contain a digit (guards "po" matching inside "Position").
            if candidate and re.search(r"\d", candidate):
                order_number = candidate
                break
        if order_number:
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

    invoice_guard = bool(_INVOICE_GUARD_PATTERN.search(text)) and not type_hit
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

    order_date = _parse_order_date(text, db)
    decision.add_node(
        name="order_date_detected",
        value=order_date is not None,
        reason_code="order_date_pattern_match" if order_date else "order_date_missing",
        confidence=0.55 if order_date else 0.0,
        detail=order_date.isoformat() if order_date else None,
    )
    if order_date is not None:
        decision.accepted_fields["order_date"] = order_date.isoformat()

    contract_number = _contract_number_from_text(text, db)
    decision.add_node(
        name="order_contract_number_detected",
        value=bool(contract_number),
        reason_code="order_contract_number_match" if contract_number else "order_contract_number_missing",
        confidence=0.68 if contract_number else 0.0,
        detail=contract_number,
    )
    if contract_number:
        decision.accepted_fields["contract_number"] = contract_number

    period_start, period_end = _service_period_from_text(text, db)
    decision.add_node(
        name="order_service_period_detected",
        value=period_start is not None and period_end is not None,
        reason_code="order_service_period_match" if period_start and period_end else "order_service_period_missing",
        confidence=0.7 if period_start and period_end else 0.0,
        detail=f"{period_start}..{period_end}" if period_start and period_end else None,
    )
    if period_start:
        decision.accepted_fields["service_period_start"] = period_start.isoformat()
    if period_end:
        decision.accepted_fields["service_period_end"] = period_end.isoformat()

    project_number = _project_number_from_text(text, db)
    decision.add_node(
        name="order_project_number_detected",
        value=bool(project_number),
        reason_code="order_project_number_match" if project_number else "order_project_number_missing",
        confidence=0.62 if project_number else 0.0,
        detail=project_number,
    )
    if project_number:
        decision.accepted_fields["project_number"] = project_number

    # Amounts: reuse the invoice amount breakdown (orders carry Nettobetrag/USt/Brutto).
    from app.services.matchers.invoice_bool import extract_invoice_amount_breakdown

    amount_breakdown = extract_invoice_amount_breakdown(text, db=db) if has_text else {}
    amount_field_map = {
        "gross": "value_gross_euro",
        "net": "value_net_euro",
        "vat": "value_vat_euro",
        "vat_percent": "value_vat_percent",
    }
    amount_hit = False
    for breakdown_key, field_key in amount_field_map.items():
        value = amount_breakdown.get(breakdown_key)
        if value is not None and str(value).strip() != "":
            decision.accepted_fields[field_key] = str(value)
            amount_hit = True
    decision.add_node(
        name="order_amounts_detected",
        value=amount_hit,
        reason_code="order_amounts_match" if amount_hit else "order_amounts_missing",
        confidence=0.6 if amount_hit else 0.0,
    )

    # Position lines (isolated extractor; same keys as DocumentOrderLine).
    from app.services.matchers.order_lines_extract import extract_order_lines_from_text

    lines = extract_order_lines_from_text(text)
    decision.add_node(
        name="order_lines_detected",
        value=bool(lines),
        reason_code="order_lines_match" if lines else "order_lines_missing",
        confidence=0.55 if lines else 0.0,
        detail=str(len(lines)) if lines else None,
    )
    if lines:
        decision.accepted_fields["lines"] = lines

    notes_meta: dict[str, str] = {}

    # Direction (received/sent) + content-based party resolution + DB-fill (UUID-referenced).
    from app.services.matchers.order_parties import detect_direction, resolve_order_parties

    direction = detect_direction(text, db)
    decision.add_node(
        name="order_direction_detected",
        value=bool(direction),
        reason_code=f"order_direction_{direction}" if direction else "order_direction_unknown",
        confidence=0.7 if direction else 0.0,
        detail=direction,
    )
    if direction:
        decision.accepted_fields["direction"] = direction

    if db is not None:
        parties = resolve_order_parties(db, text=text, direction=direction)
        for node_name, confidence, detail in parties.get("nodes", []):
            decision.add_node(
                name=node_name,
                value=True,
                reason_code=f"{node_name}_text",
                confidence=float(confidence),
                detail=detail,
            )
        if parties.get("mandant_id"):
            decision.accepted_fields["mandant_id"] = parties["mandant_id"]
        if parties.get("sender_type"):
            decision.accepted_fields["sender_type"] = parties["sender_type"]
        if parties.get("sender_reference_id"):
            decision.accepted_fields["sender_reference_id"] = parties["sender_reference_id"]
        if parties.get("construction_site_id"):
            decision.accepted_fields["construction_site_id"] = parties["construction_site_id"]
        for block_key in ("auftraggeber", "auftragnehmer"):
            block = parties.get(block_key) or {}
            for sub_key, sub_val in block.items():
                if str(sub_val or "").strip():
                    decision.accepted_fields[f"{block_key}_{sub_key}"] = str(sub_val)
        notes_meta.update({k: v for k, v in (parties.get("notes_meta") or {}).items() if v})

    if notes_meta:
        decision.accepted_fields["notes"] = json.dumps(notes_meta, ensure_ascii=False)

    if not order_number:
        decision.required_missing.append("order_number")

    return decision


def validate_decision(decision: Decision, *, doc_type_code: str | None = None) -> tuple[Decision, list[str]]:
    from app.services.matchers.heuristic_engine import FieldEngine

    return FieldEngine.validate_decision(decision, doc_type_code=str(doc_type_code or decision.doc_type_code or ""))


__all__ = ["evaluate", "validate_decision"]
