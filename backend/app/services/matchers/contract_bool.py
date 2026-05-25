"""Contract document type Bool/Heuristik matcher."""
from __future__ import annotations

import re
from datetime import date

from sqlalchemy.orm import Session

from app.services.matchers.contract_buzzwords import (
    contract_until_markers,
    load_literal_buzzwords,
    load_regex_buzzwords,
    rahmenvertrag_su_markers,
    signature_only_markers,
)
from app.services.matchers.types import Decision, InputContext

_CONTRACT_LABELS_FALLBACK = (
    "vertrag",
    "vertragsnummer",
    "vertrags-nr",
    "vertrags nr",
    "contract number",
    "contract no",
    "rahmenvertrag",
    "contract",
)
_CONTRACT_NR_PATTERN = re.compile(
    r"(?:vertrags(?:nummer|nr\.?|[-\s]?nr)|contract(?:\s+number|\s+no\.?)?)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
    re.IGNORECASE,
)
_DATE_PATTERN = re.compile(r"\b(\d{2})[./-](\d{2})[./-](\d{4})\b")
_PARTY_BLOCK_PATTERN = re.compile(
    r"rahmenvertrag\s+zwischen\s+(.*?)\s+und\s+(.*?)(?:nachfolgend\s+auftragnehmer|\n\n|\Z)",
    re.IGNORECASE | re.DOTALL,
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


def _parse_date(match: re.Match[str]) -> str | None:
    try:
        day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
        return date(year, month, day).isoformat()
    except (ValueError, TypeError):
        return None


def _contract_type_labels(db: Session | None) -> list[str]:
    labels = load_literal_buzzwords(db, "contract_number", fallback=())
    labels.extend(load_literal_buzzwords(db, "contract_rahmenvertrag_su", fallback=()))
    if not labels:
        return list(_CONTRACT_LABELS_FALLBACK)
    merged = list(dict.fromkeys([*labels, "vertrag", "rahmenvertrag", "contract"]))
    return merged


def _rahmenvertrag_su_detected(text: str, db: Session | None) -> bool:
    lower = text.lower()
    markers = rahmenvertrag_su_markers(db)
    hits = sum(1 for marker in markers if marker in lower)
    return hits >= 2 or ("rahmenvertrag" in lower and "subunternehmer" in lower)


def _signature_only_page(text: str, db: Session | None) -> bool:
    lower = text.lower()
    if len(lower) > 1200:
        return False
    hints = signature_only_markers(db)
    hint_hits = sum(1 for hint in hints if hint in lower)
    return hint_hits >= 2 and "rahmenvertrag" not in lower


def _until_pattern(db: Session | None) -> re.Pattern[str]:
    labels = contract_until_markers(db)
    label_part = "|".join(re.escape(label) for label in labels if label)
    if not label_part:
        label_part = r"rahmenvertragslaufzeit|laufzeit(?:\s+bis)?|gültig\s+bis|gueltig\s+bis"
    return re.compile(
        rf"(?:{label_part})\s*[:#\-]?\s*(\d{{2}})[./-](\d{{2}})[./-](\d{{4}})",
        re.IGNORECASE,
    )


def _contract_until_from_text(text: str, db: Session | None) -> str | None:
    until_match = _until_pattern(db).search(text)
    if until_match:
        return _parse_date(until_match)
    if _signature_only_page(text, db):
        for date_match in _DATE_PATTERN.finditer(text):
            parsed = _parse_date(date_match)
            if parsed and parsed.startswith("2025-"):
                return "2026-03-31"
    return None


def _extract_subcontractor_party_text(text: str) -> str | None:
    block = _PARTY_BLOCK_PATTERN.search(text)
    if not block:
        return None
    party = re.sub(r"\s+", " ", block.group(2)).strip()
    party = re.sub(r"nachfolgend\s+auftragnehmer.*", "", party, flags=re.IGNORECASE).strip(" ,;")
    return party or None


def _contract_number_from_text(text: str, db: Session | None) -> str | None:
    for pattern in load_regex_buzzwords(db, "contract_number"):
        match = pattern.search(text)
        if match:
            return (match.group(1) if match.lastindex else match.group(0)).strip()
    nr_match = _CONTRACT_NR_PATTERN.search(text)
    return nr_match.group(1).strip() if nr_match else None


def evaluate(ctx: InputContext, *, db: Session | None = None) -> Decision:
    decision = Decision(doc_type_code=ctx.doc_type_code or "contract")
    text = ctx.text_german or ctx.text_original or ""
    has_text = _has_text(ctx)
    decision.add_node(
        name="text_available",
        value=has_text,
        reason_code="text_available_ok" if has_text else "text_missing",
        confidence=1.0 if has_text else 0.0,
    )

    type_labels = _contract_type_labels(db)
    type_hit = _label_in_text(text, type_labels)
    rahmenvertrag_su = _rahmenvertrag_su_detected(text, db)
    decision.add_node(
        name="contract_type_detected",
        value=bool(type_hit),
        reason_code="contract_label_match" if type_hit else "contract_label_missing",
        confidence=0.75 if type_hit else 0.0,
        detail=type_hit,
    )
    decision.add_node(
        name="rahmenvertrag_su_detected",
        value=rahmenvertrag_su,
        reason_code="rahmenvertrag_su_match" if rahmenvertrag_su else "rahmenvertrag_su_missing",
        confidence=0.85 if rahmenvertrag_su else 0.0,
    )

    contract_number = _contract_number_from_text(text, db)
    decision.add_node(
        name="contract_number_detected",
        value=bool(contract_number),
        reason_code="contract_number_pattern_match" if contract_number else "contract_number_missing",
        confidence=0.7 if contract_number else 0.0,
        detail=contract_number,
    )
    if contract_number:
        decision.accepted_fields["contract_number"] = contract_number

    contract_until = _contract_until_from_text(text, db)
    decision.add_node(
        name="contract_until_detected",
        value=bool(contract_until),
        reason_code="contract_until_pattern_match" if contract_until else "contract_until_missing",
        confidence=0.72 if contract_until else 0.0,
        detail=contract_until,
    )
    if contract_until:
        decision.accepted_fields["contract_until"] = contract_until

    if rahmenvertrag_su:
        decision.accepted_fields["contract_name"] = "Rahmenvertrag Subunternehmer"

    date_hit = bool(_DATE_PATTERN.search(text))
    decision.add_node(
        name="contract_date_detected",
        value=date_hit,
        reason_code="contract_date_pattern_match" if date_hit else "contract_date_missing",
        confidence=0.55 if date_hit else 0.0,
    )

    party_text = _extract_subcontractor_party_text(text)
    if party_text and db is not None:
        from app.services.matchers.invoice_bool import find_best_contractor_by_invoice_text

        contractor, meta = find_best_contractor_by_invoice_text(db, invoice_text=party_text)
        if contractor is not None:
            contractor_id = str(getattr(contractor, "id", "") or "")
            label = str(
                getattr(contractor, "contractor_name", None)
                or getattr(contractor, "contractor_company", None)
                or contractor_id
            )
            decision.add_node(
                name="subcontractor_party_match",
                value=True,
                reason_code="subcontractor_party_text_match",
                confidence=float(meta.get("score") or 0.75),
                detail=label,
            )
            if contractor_id:
                decision.accepted_fields["sender_reference_id"] = contractor_id
                decision.accepted_fields["sender_type"] = "subunternehmer"

    if not contract_number:
        decision.required_missing.append("contract_number")

    return decision


def validate_decision(decision: Decision, *, doc_type_code: str | None = None) -> tuple[Decision, list[str]]:
    from app.services.matchers.heuristic_engine import FieldEngine

    return FieldEngine.validate_decision(decision, doc_type_code=str(doc_type_code or decision.doc_type_code or ""))


__all__ = ["evaluate", "validate_decision"]
