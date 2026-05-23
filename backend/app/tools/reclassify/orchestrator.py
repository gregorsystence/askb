"""Reclassification pipeline orchestrator (single + batch)."""
from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from sqlalchemy.orm import Session

from app.tools.reclassify.classify_document import classify_document_for_reclassification
from app.tools.reclassify.doc_types.registry import field_schema_for_code, merge_accepted_with_user_fields
from app.tools.reclassify.match_entity import match_entity_for_reclassification
from app.tools.reclassify.persist_document import persist_reclassification
from app.tools.reclassify.read_text import read_document_text
from app.tools.reclassify.schemas import (
    ReclassificationBatchResponse,
    ReclassificationRequest,
    ReclassificationResponse,
    ReclassificationStepRead,
)
from app.tools.reclassify.targets import Scope, load_reclassify_target


def _decision_to_fields(decision) -> dict[str, Any]:
    return dict(decision.accepted_fields or {})


def run_reclassification(
    db: Session,
    *,
    request: ReclassificationRequest,
    mode: Literal["preview", "apply"],
    user_id: UUID | None = None,
) -> ReclassificationResponse:
    target = load_reclassify_target(db, scope=request.scope, target_id=request.target_id)

    read_result = read_document_text(
        db,
        content_hash=target.content_hash,
        file_path=target.file_path,
        filename=target.filename,
        mime_type=target.mime_type,
        contractor_hint=request.prematch_label or target.sender_name,
        existing_text_original=target.text_original,
        existing_text_german=target.text_german,
    )

    match_result = match_entity_for_reclassification(
        db,
        sender_email=target.sender_email,
        sender_name=target.sender_name,
        subject=target.subject,
        body_preview=target.body_preview,
        attachment_names=list(target.attachment_names or []),
        entity_kind_override=request.entity_kind,
        prematch_entity_id_override=str(request.prematch_entity_id) if request.prematch_entity_id else None,
        prematch_label_override=request.prematch_label,
    )

    schema = field_schema_for_code(request.document_type_code)
    doc_code = str(request.document_type_code or "").strip()

    merged_fields: dict[str, Any] = dict(request.fields or {})
    decision_flags: list[str] = []
    decision_missing: list[str] = []
    llm_used = False
    llm_revalidated = False
    classification_source = "engine"

    if request.scope == "stage-attachment" and target.stage_item is not None and target.stage_attachment is not None:
        from app.services.email_stage import build_attachment_document_preview, build_attachment_invoice_preview
        from app.services.matchers.heuristic_engine import INVOICE_DOC_TYPES

        item = target.stage_item
        att = target.stage_attachment
        if match_result.entity_kind:
            item.entity_kind = match_result.entity_kind
        if match_result.prematch_entity_id:
            item.prematch_entity_id = match_result.prematch_entity_id
        if match_result.prematch_label:
            item.prematch_label = match_result.prematch_label
        att.extracted_classification = doc_code
        if doc_code in INVOICE_DOC_TYPES:
            preview = build_attachment_invoice_preview(item, att, allow_llm_fallback=False)
            merged_fields = merge_accepted_with_user_fields(dict(preview.get("prefill") or {}), request.fields)
            decision_missing = list(preview.get("required_missing") or [])
            decision_flags = list(preview.get("validation_flags") or [])
            classification_source = "invoice_preview_engine"
        else:
            preview = build_attachment_document_preview(item, att)
            merged_fields = merge_accepted_with_user_fields(dict(preview.get("prefill") or {}), request.fields)
            decision_missing = list(preview.get("required_missing") or [])
            decision_flags = list(preview.get("validation_flags") or [])
            classification_source = "document_preview_engine"
    else:
        classify_result = classify_document_for_reclassification(
            db,
            document_type_code=request.document_type_code,
            text_original=read_result.text_original,
            text_german=read_result.text_german,
            attachment_filename=target.filename,
            mime_type=target.mime_type,
            sender_email=target.sender_email,
            entity_kind=match_result.entity_kind,
            prematch_entity_id=match_result.prematch_entity_id,
            extracted_features={"reclassify": True},
            field_schema=schema,
        )
        decision = classify_result.decision
        merged_fields = merge_accepted_with_user_fields(_decision_to_fields(decision), request.fields)
        decision_missing = list(decision.required_missing or [])
        decision_flags = list(decision.validation_flags or [])
        llm_used = bool(decision.llm_used)
        llm_revalidated = bool(decision.llm_revalidated)
        classification_source = classify_result.classification_source

    steps = ReclassificationStepRead(
        text_original=read_result.text_original,
        text_german=read_result.text_german,
        read_source=read_result.read_source,
        cache_hit=read_result.cache_hit,
        entity_kind=match_result.entity_kind,
        prematch_entity_id=match_result.prematch_entity_id,
        prematch_label=match_result.prematch_label or request.prematch_label,
        matching_status=match_result.matching_status,
        prematch_confidence=match_result.prematch_confidence,
        candidates=match_result.candidates,
        accepted_fields=merged_fields,
        required_missing=decision_missing,
        blocking_reasons=[],
        validation_flags=decision_flags,
        field_schema=schema,
        llm_used=llm_used,
        llm_revalidated=llm_revalidated,
    )

    apply_result = None
    if mode == "apply":
        from app.services.matchers.types import Decision

        apply_decision = Decision(
            doc_type_code=doc_code,
            accepted_fields=merged_fields,
            required_missing=decision_missing,
            validation_flags=decision_flags,
        )
        apply_result = persist_reclassification(
            db,
            scope=request.scope,
            target=target,
            decision=apply_decision,
            document_type_code=request.document_type_code,
            entity_kind=match_result.entity_kind,
            prematch_entity_id=match_result.prematch_entity_id,
            prematch_label=match_result.prematch_label or request.prematch_label,
            user_fields=request.fields,
            user_id=user_id,
        )

    return ReclassificationResponse(
        scope=request.scope,
        target_id=str(request.target_id),
        document_type_code=request.document_type_code,
        mode=mode,
        steps=steps,
        apply_result=apply_result,
    )


def run_reclassification_batch(
    db: Session,
    *,
    items: list[ReclassificationRequest],
    mode: Literal["preview", "apply"],
    user_id: UUID | None = None,
) -> ReclassificationBatchResponse:
    results: list[ReclassificationResponse | dict[str, Any]] = []
    failed = 0
    for item in items:
        try:
            results.append(run_reclassification(db, request=item, mode=mode, user_id=user_id))
        except Exception as exc:  # noqa: BLE001
            failed += 1
            results.append({"ok": False, "target_id": str(item.target_id), "error": str(exc)})
    return ReclassificationBatchResponse(
        mode=mode,
        processed=len(items) - failed,
        failed=failed,
        results=results,
    )
