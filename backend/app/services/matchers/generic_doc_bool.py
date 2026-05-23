"""Fallback generic document Bool matcher (no specific doc-type module)."""
from __future__ import annotations

from app.services.matchers.types import Decision, InputContext


def _has_text(ctx: InputContext) -> bool:
    body = (ctx.text_german or ctx.text_original or "").strip()
    return len(body) > 0


def evaluate(ctx: InputContext) -> Decision:
    decision = Decision(doc_type_code=ctx.doc_type_code or "other")
    has_text = _has_text(ctx)
    decision.add_node(
        name="text_available",
        value=has_text,
        reason_code="text_available_ok" if has_text else "text_missing",
        confidence=1.0 if has_text else 0.0,
    )
    decision.add_node(
        name="generic_doc_recognized",
        value=True,
        reason_code="fallback_generic_doc",
        confidence=0.3,
    )
    return decision


def validate_decision(decision: Decision, *, doc_type_code: str | None = None) -> tuple[Decision, list[str]]:
    from app.services.matchers.heuristic_engine import FieldEngine

    return FieldEngine.validate_decision(decision, doc_type_code=str(doc_type_code or decision.doc_type_code or ""))


__all__ = ["evaluate", "validate_decision"]
