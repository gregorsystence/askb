"""Step 3: doc-type bool + heuristic engine classification."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.services.matchers.heuristic_engine import FieldEngine, HeuristicEngine
from app.services.matchers.route import evaluate_for_doctype
from app.services.matchers.types import Decision, InputContext
from app.tools.reclassify.doc_types.registry import field_schema_for_code


@dataclass(slots=True)
class ClassifyDocumentResult:
    decision: Decision
    field_schema: list[dict[str, Any]] = field(default_factory=list)
    classification_source: str = ""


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
    engine = HeuristicEngine()
    class_decision, _type_detect = engine.run_attachment_classification(
        db=db,
        subject=None,
        sender=sender_email,
        body_hint=None,
        attachment_name=attachment_filename,
        text_original=text_original,
        text_german=text_german,
        entity_kind=entity_kind,
        invoke_llm_classify=True,
    )
    routed_code = str(document_type_code or class_decision.doc_type_code or "").strip()
    ctx = InputContext(
        doc_type_code=routed_code,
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
    decision, _flags = FieldEngine.validate_decision(decision, doc_type_code=routed_code)
    schema_code = routed_code or class_decision.doc_type_code
    schema = list(field_schema or field_schema_for_code(schema_code))
    return ClassifyDocumentResult(
        decision=decision,
        field_schema=schema,
        classification_source=class_decision.source,
    )
