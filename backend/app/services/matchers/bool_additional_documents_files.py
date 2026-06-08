"""Additional attachment document types Bool/heuristic matcher."""
from __future__ import annotations

import re

from app.services.matchers.types import Decision, InputContext

# Scale notation regex: "1:50", "1:100", "1:200", "skala 1:", "m 1:", etc.
_SCALE_RE = re.compile(r"\b(?:skala\s+1\s*:|m\s+1\s*:|maßstab\s+1\s*:|1\s*:\s*\d{2,4})\b")

# Strong German construction-plan keywords (without bare "plan")
_PLAN_DE = frozenset([
    "baustellenplan", "bauplan", "grundriss", "lageplan",
    "technische zeichnung", "planzeichnung", "schnittzeichnung",
    "maßstab", "draufsicht", "baufeldplan", "construction plan",
])

# Strong Polish construction-plan keywords
_PLAN_PL = frozenset([
    "plan budowy", "rysunek techniczny", "rzut", "przekrój",
    "plan sytuacyjny", "schemat", "projekt techniczny",
])

# Filename patterns that signal construction-plan files
_PLAN_FILENAME_RE = re.compile(
    r"(?:_plan\.|_bauplan\.|_rzut\.|_zeichnung\.|\.dwg$|\.dxf$)", re.I
)


def _is_construction_plan(text: str, filename: str) -> bool:
    """Return True when the document signals a construction/technical plan."""
    # Keyword match (German or Polish)
    if any(k in text for k in _PLAN_DE) or any(k in text for k in _PLAN_PL):
        return True
    # Scale notation in text (strong title-block indicator)
    if _SCALE_RE.search(text):
        return True
    # Filename pattern match
    if filename and _PLAN_FILENAME_RE.search(filename):
        return True
    return False


def evaluate(ctx: InputContext) -> Decision:
    decision = Decision(doc_type_code=ctx.doc_type_code or "other")
    filename = (ctx.attachment_filename or "").lower()
    text = f"{filename} {ctx.text_german or ctx.text_original or ''}".lower()

    order_attachment = any(k in text for k in ("anhang", "attachment", "beilage")) and any(
        k in text for k in ("bestellung", "purchase order", "order", "po")
    )
    contract_attachment = any(k in text for k in ("anhang", "attachment", "beilage", "nachtrag")) and any(
        k in text for k in ("vertrag", "contract")
    )
    construction_plan = _is_construction_plan(text, filename)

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
