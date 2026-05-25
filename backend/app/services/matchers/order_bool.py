"""Purchase order document type Bool/Heuristik matcher."""
from __future__ import annotations

import json
import re
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.construction_site import ConstructionSite
from app.models.document_value_buzzword import DocumentValueBuzzword
from app.services.matchers.order_buzzwords import load_literal_buzzwords, load_regex_buzzwords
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


def _extract_section(text: str, start_markers: list[str], end_markers: list[str]) -> str | None:
    lower = text.lower()
    start_idx = -1
    start_len = 0
    for marker in start_markers:
        token = str(marker or "").strip().lower()
        if not token:
            continue
        idx = lower.find(token)
        if idx >= 0 and (start_idx < 0 or idx < start_idx):
            start_idx = idx
            start_len = len(token)
    if start_idx < 0:
        return None
    tail = text[start_idx + start_len :]
    tail_lower = tail.lower()
    end_idx = len(tail)
    for marker in end_markers:
        token = str(marker or "").strip().lower()
        if not token:
            continue
        idx = tail_lower.find(token)
        if idx > 0:
            end_idx = min(end_idx, idx)
    block = re.sub(r"\s+", " ", tail[:end_idx]).strip(" ,;:\n")
    return block or None


def _extract_subcontractor_block(text: str, db: Session | None) -> str | None:
    lower = text.lower()
    bestell_idx = lower.find("bestellung")
    if bestell_idx <= 0:
        return None
    header = text[:bestell_idx]
    kemberg_idx = lower.rfind("kemberg", 0, bestell_idx)
    if kemberg_idx >= 0:
        block = header[kemberg_idx + len("kemberg") :].strip()
        if block:
            return re.sub(r"\s+", " ", block).strip()
    lines = [ln.strip() for ln in header.splitlines() if ln.strip()]
    if len(lines) >= 2:
        return " ".join(lines[-4:])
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


def _normalize_site_token(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())


def _find_construction_site(
    db: Session,
    *,
    customer_id: str | None,
    delivery_text: str,
) -> tuple[ConstructionSite | None, dict[str, str | None]]:
    if not customer_id:
        return None, {"extracted_delivery_hint": delivery_text[:500]}
    try:
        from uuid import UUID

        customer_uuid = UUID(str(customer_id))
    except ValueError:
        return None, {"extracted_delivery_hint": delivery_text[:500]}

    sites = db.execute(
        select(ConstructionSite).where(
            ConstructionSite.customer_id == customer_uuid,
            ConstructionSite.deleted_at.is_(None),
        )
    ).scalars().all()
    if not sites:
        return None, {"extracted_delivery_hint": delivery_text[:500]}

    delivery_norm = _normalize_site_token(delivery_text)
    best: ConstructionSite | None = None
    best_score = 0
    for site in sites:
        score = 0
        name_norm = _normalize_site_token(site.name)
        addr_norm = _normalize_site_token(site.address)
        if name_norm and name_norm in delivery_norm:
            score += 4
        if addr_norm and len(addr_norm) >= 8 and addr_norm in delivery_norm:
            score += 3
        for token in re.findall(r"[a-z0-9]{5,}", delivery_norm):
            if token in name_norm or token in addr_norm:
                score += 1
        if score > best_score:
            best_score = score
            best = site
    if best is not None and best_score >= 3:
        return best, {"extracted_delivery_hint": delivery_text[:500]}
    return None, {"extracted_delivery_hint": delivery_text[:500], "suggested_construction_site": delivery_text[:500]}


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

    notes_meta: dict[str, str] = {}

    if db is not None:
        from app.services.matchers.invoice_bool import (
            find_best_contractor_by_invoice_text,
            find_best_customer_by_invoice_text,
            find_best_mandant_by_invoice_text,
        )

        delivery_markers = load_literal_buzzwords(db, "order_delivery_section", fallback=("lieferanschrift",))
        billing_markers = load_literal_buzzwords(db, "order_billing_section", fallback=("rechnungsanschrift",))
        delivery_block = _extract_section(text, delivery_markers, billing_markers)
        billing_block = _extract_section(
            text,
            billing_markers,
            ["beschreibung", "leistungsbeschreibung", "bestellbetrag", "leistungszeitraum"],
        )

        subcontractor_block = _extract_subcontractor_block(text, db)
        contractor_text = subcontractor_block or text
        contractor, contractor_meta = find_best_contractor_by_invoice_text(db, invoice_text=contractor_text)
        if contractor is not None:
            contractor_id = str(getattr(contractor, "id", "") or "")
            label = str(
                getattr(contractor, "contractor_name", None)
                or getattr(contractor, "contractor_company", None)
                or contractor_id
            )
            decision.add_node(
                name="subcontractor_order_match",
                value=True,
                reason_code="subcontractor_order_text_match",
                confidence=float(contractor_meta.get("score") or 0.7),
                detail=label,
            )
            if contractor_id:
                decision.accepted_fields["sender_reference_id"] = contractor_id
                decision.accepted_fields["sender_type"] = "subunternehmer"

        mandant_text = billing_block or text
        mandant, mandant_meta = find_best_mandant_by_invoice_text(db, invoice_text=mandant_text)
        if mandant is not None:
            mandant_id = str(getattr(mandant, "id", "") or "")
            decision.add_node(
                name="order_mandant_match",
                value=True,
                reason_code="order_mandant_text_match",
                confidence=float(mandant_meta.get("score") or 0.7),
                detail=str(getattr(mandant, "company_name", None) or mandant_id),
            )
            if mandant_id:
                decision.accepted_fields["mandant_id"] = mandant_id
        if billing_block:
            notes_meta["extracted_billing_hint"] = billing_block[:500]

        if delivery_block:
            customer, customer_meta = find_best_customer_by_invoice_text(db, invoice_text=delivery_block)
            customer_id = str(getattr(customer, "id", "") or "") if customer is not None else None
            if customer is not None:
                decision.add_node(
                    name="order_delivery_customer_match",
                    value=True,
                    reason_code="order_delivery_customer_text_match",
                    confidence=float(customer_meta.get("score") or 0.65),
                    detail=str(getattr(customer, "company_name", None) or customer_id),
                )
            site, site_meta = _find_construction_site(db, customer_id=customer_id, delivery_text=delivery_block)
            notes_meta.update({k: v for k, v in site_meta.items() if v})
            if site is not None:
                decision.add_node(
                    name="order_construction_site_match",
                    value=True,
                    reason_code="order_construction_site_text_match",
                    confidence=0.72,
                    detail=str(site.name),
                )
                decision.accepted_fields["construction_site_id"] = str(site.id)

    if notes_meta:
        decision.accepted_fields["notes"] = json.dumps(notes_meta, ensure_ascii=False)

    if not order_number:
        decision.required_missing.append("order_number")

    return decision


def validate_decision(decision: Decision, *, doc_type_code: str | None = None) -> tuple[Decision, list[str]]:
    from app.services.matchers.heuristic_engine import FieldEngine

    return FieldEngine.validate_decision(decision, doc_type_code=str(doc_type_code or decision.doc_type_code or ""))


__all__ = ["evaluate", "validate_decision"]
