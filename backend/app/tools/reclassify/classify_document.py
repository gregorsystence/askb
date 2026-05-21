"""Step 3: doc-type bool + LLM classification."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.services.matchers.route import evaluate_for_doctype
from app.services.matchers.types import Decision, InputContext


@dataclass(slots=True)
class ClassifyDocumentResult:
    decision: Decision
    field_schema: list[dict[str, Any]] = field(default_factory=list)


def classify_document_for_reclassification(
    db: Session,
    *,
    document_type_code: str,
    text_original: str,
    text_german: str | None,
    attachment_filename: str | None,
    mime_type: str | None,
    sender_email: str | None,
    entity_kind: str | None,
    prematch_entity_id: str | None,
    extracted_features: dict[str, Any] | None = None,
    field_schema: list[dict[str, Any]] | None = None,
) -> ClassifyDocumentResult:
    ctx = InputContext(
        doc_type_code=document_type_code,
        text_original=text_original or "",
        text_german=text_german,
        ocr_status="done" if (text_original or "").strip() else "queued",
        attachment_filename=attachment_filename,
        mime_type=mime_type,
        sender_email=sender_email,
        prematch_entity_kind=entity_kind,
        prematch_entity_id=prematch_entity_id,
        extracted_features=dict(extracted_features or {}),
    )
    decision = evaluate_for_doctype(ctx, db=db)
    return ClassifyDocumentResult(decision=decision, field_schema=list(field_schema or []))
