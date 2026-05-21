"""Additional attachment document types Bool/heuristic matcher."""
from __future__ import annotations

from app.services.matchers.types import Decision, InputContext


def evaluate(ctx: InputContext) -> Decision:
    decision = Decision(doc_type_code=ctx.doc_type_code or "other")
    text = f"{ctx.attachment_filename or ''} {ctx.text_german or ctx.text_original or ''}".lower()

    order_attachment = any(k in text for k in ("anhang", "attachment", "beilage")) and any(
        k in text for k in ("bestellung", "purchase order", "order", "po")
    )
    contract_attachment = any(k in text for k in ("anhang", "attachment", "beilage", "nachtrag")) and any(
        k in text for k in ("vertrag", "contract")
    )
    construction_plan = any(k in text for k in ("baustellenplan", "bauplan", "construction plan", "grundriss", "plan"))

    if order_attachment:
        code = "order_attachment"
    elif contract_attachment:
        code = "contract_attachment"
    elif construction_plan:
        code = "construction_plan"
    else:
        code = ctx.doc_type_code or "other"

    decision.doc_type_code = code
    decision.add_node(
        name="additional_doc_type_detected",
        value=code in {"order_attachment", "contract_attachment", "construction_plan"},
        reason_code=f"additional_doc_{code}" if code != "other" else "additional_doc_none",
        confidence=0.7 if code != "other" else 0.0,
        detail=code,
    )
    if code != "other":
        decision.accepted_fields["document_type_code"] = code
    return decision


__all__ = ["evaluate"]
