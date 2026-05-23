"""Contract document type Bool/Heuristik matcher."""
from __future__ import annotations

import re

from app.services.matchers.types import Decision, InputContext

_CONTRACT_LABELS = (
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
    decision = Decision(doc_type_code=ctx.doc_type_code or "contract")
    text = ctx.text_german or ctx.text_original or ""
    has_text = _has_text(ctx)
    decision.add_node(
        name="text_available",
        value=has_text,
        reason_code="text_available_ok" if has_text else "text_missing",
        confidence=1.0 if has_text else 0.0,
    )

    type_hit = _label_in_text(text, _CONTRACT_LABELS)
    decision.add_node(
        name="contract_type_detected",
        value=bool(type_hit),
        reason_code="contract_label_match" if type_hit else "contract_label_missing",
        confidence=0.75 if type_hit else 0.0,
        detail=type_hit,
    )

    nr_match = _CONTRACT_NR_PATTERN.search(text)
    contract_number = nr_match.group(1).strip() if nr_match else None
    decision.add_node(
        name="contract_number_detected",
        value=bool(contract_number),
        reason_code="contract_number_pattern_match" if contract_number else "contract_number_missing",
        confidence=0.7 if contract_number else 0.0,
        detail=contract_number,
    )
    if contract_number:
        decision.accepted_fields["contract_number"] = contract_number

    date_hit = bool(_DATE_PATTERN.search(text))
    decision.add_node(
        name="contract_date_detected",
        value=date_hit,
        reason_code="contract_date_pattern_match" if date_hit else "contract_date_missing",
        confidence=0.55 if date_hit else 0.0,
    )

    if not contract_number:
        decision.required_missing.append("contract_number")

    return decision


def validate_decision(decision: Decision, *, doc_type_code: str | None = None) -> tuple[Decision, list[str]]:
    from app.services.matchers.heuristic_engine import FieldEngine

    return FieldEngine.validate_decision(decision, doc_type_code=str(doc_type_code or decision.doc_type_code or ""))


__all__ = ["evaluate", "validate_decision"]
