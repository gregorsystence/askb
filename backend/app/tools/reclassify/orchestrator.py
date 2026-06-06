"""Reclassification pipeline orchestrator (single + batch)."""
from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from sqlalchemy.orm import Session

from app.services.document_preview_engine import DocumentPreviewRequest, run_document_preview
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
from app.tools.reclassify.targets import load_reclassify_target

_CLASSIFICATION_STATUSES = {"not_finalized", "finalized"}
_INVOICE_RECLASSIFY_CODES = {
    "supplier_invoice",
    "subcontractor_invoice",
    "invoice",
    "rechnung",
    "faktura",
    "invoice_attachment",
}


def _normalize_reclassify_fields(
    *,
    doc_code: str,
    fields: dict[str, Any],
) -> dict[str, Any]:
    """Sanitize user/editable fields before apply.

    Reclassify UI fields can carry display-state artifacts in edge cases
    (e.g. `classification_status` shown as "filled / Engine / 1"), which must never
    be persisted as a status enum.
    """
    out = dict(fields or {})
    if doc_code in _INVOICE_RECLASSIFY_CODES:
        raw_status = str(out.get("classification_status") or "").strip().lower()
        if raw_status:
            if raw_status not in _CLASSIFICATION_STATUSES:
                out["classification_status"] = "not_finalized"
        else:
            out["classification_status"] = "not_finalized"
    return out


def _expand_fields_to_schema(fields: dict[str, Any], schema: list[dict[str, Any]]) -> dict[str, Any]:
    out = dict(fields or {})
    for entry in schema:
        key = str(entry.get("key") or "").strip()
        if key and key not in out:
            out[key] = None
    return out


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

    entity_kind = match_result.entity_kind or request.entity_kind
    prematch_entity_id = match_result.prematch_entity_id or (
        str(request.prematch_entity_id) if request.prematch_entity_id else None
    )
    prematch_label = match_result.prematch_label or request.prematch_label

    preview_result = run_document_preview(
        db,
        DocumentPreviewRequest(
            scope=request.scope,
            target_id=request.target_id,
            document_type_code=doc_code,
            entity_kind=entity_kind,
            prematch_entity_id=prematch_entity_id,
            prematch_label=prematch_label,
            prematch_contact_id=str(request.prematch_contact_id or "").strip() or None,
            mail_classification=str(request.mail_classification or "").strip() or None,
            user_fields=dict(request.fields or {}),
            allow_llm_fallback=False,
            text_original=read_result.text_original,
            text_german=read_result.text_german,
        ),
    )

    merged_fields = merge_accepted_with_user_fields(dict(preview_result.prefill or {}), request.fields)
    merged_fields = _expand_fields_to_schema(merged_fields, schema)
    merged_fields = _normalize_reclassify_fields(doc_code=doc_code, fields=merged_fields)

    # For timesheet reclassification: enrich merged_fields with lines/employees/
    # document_subtype which are not part of the scalar prefill but are required
    # for the TimesheetLinesEditor / TimesheetEmployeesEditor in the frontend.
    _TIMESHEET_RECLASSIFY_CODES = {
        "subcontractor_timesheet", "customer_timesheet",
        "internal_timesheet", "stundenzettel",
    }
    if doc_code in _TIMESHEET_RECLASSIFY_CODES and target.stage_attachment and target.stage_item:
        from app.services.email_stage import (
            _refresh_attachment_preview_cache,
            build_attachment_document_preview,
        )
        try:
            _refresh_attachment_preview_cache(db, item=target.stage_item, att=target.stage_attachment)
            ts_preview = build_attachment_document_preview(target.stage_item, target.stage_attachment)
            for key in ("lines", "employees", "document_subtype", "worker_matches", "worker_entity_id"):
                val = ts_preview.get(key)
                if val is not None:
                    merged_fields[key] = val
        except Exception:
            pass  # graceful degradation — form shows correct layout, data may be empty

    steps = ReclassificationStepRead(
        text_original=read_result.text_original,
        text_german=read_result.text_german,
        read_source=read_result.read_source,
        cache_hit=read_result.cache_hit,
        entity_kind=entity_kind,
        prematch_entity_id=prematch_entity_id,
        prematch_label=prematch_label,
        prematch_contact_id=str(request.prematch_contact_id or "").strip() or None,
        mail_classification=str(request.mail_classification or "").strip() or None,
        matching_status=match_result.matching_status,
        prematch_confidence=match_result.prematch_confidence,
        candidates=match_result.candidates,
        accepted_fields=merged_fields,
        field_meta=dict(preview_result.field_meta or {}),
        required_missing=list(preview_result.required_missing or []),
        blocking_reasons=list(preview_result.blocking_reasons or []),
        validation_flags=list(preview_result.validation_flags or []),
        field_schema=schema,
        fillable_count=preview_result.fillable_count,
        fillable_total=preview_result.fillable_total,
        classification_source=preview_result.classification_source,
        commit_eligible=preview_result.commit_eligible,
        llm_used=False,
        llm_revalidated=False,
    )

    apply_result = None
    if mode == "apply":
        from app.services.matchers.types import Decision

        apply_decision = Decision(
            doc_type_code=doc_code,
            accepted_fields=merged_fields,
            required_missing=list(preview_result.required_missing or []),
            validation_flags=list(preview_result.validation_flags or []),
        )
        apply_result = persist_reclassification(
            db,
            scope=request.scope,
            target=target,
            decision=apply_decision,
            document_type_code=request.document_type_code,
            entity_kind=entity_kind,
            prematch_entity_id=prematch_entity_id,
            prematch_label=prematch_label,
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
