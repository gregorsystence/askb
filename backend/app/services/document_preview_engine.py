"""Single document preview engine — Email-Importer SoT, callable from all flows."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.tools.reclassify.targets import load_reclassify_target

PreviewScope = Literal["stage-attachment", "committed-document"]

_INVOICE_PREVIEW_CODES = frozenset(
    {
        "supplier_invoice",
        "subcontractor_invoice",
        "ausgangsrechnung",
        "invoice",
        "rechnung",
        "faktura",
    }
)


@dataclass(slots=True)
class DocumentPreviewRequest:
    scope: PreviewScope
    target_id: UUID
    document_type_code: str
    entity_kind: str | None = None
    prematch_entity_id: str | None = None
    prematch_label: str | None = None
    prematch_contact_id: str | None = None
    mail_classification: str | None = None
    user_fields: dict[str, Any] = field(default_factory=dict)
    allow_llm_fallback: bool = False
    text_original: str | None = None
    text_german: str | None = None


@dataclass(slots=True)
class DocumentPreviewResult:
    document_type_code: str
    prefill: dict[str, Any]
    field_meta: dict[str, Any]
    required_missing: list[str]
    validation_flags: list[str]
    classification_source: str
    fillable_count: int
    fillable_total: int
    commit_eligible: bool = False
    edge_case_report: dict[str, Any] = field(default_factory=dict)
    blocking_reasons: list[str] = field(default_factory=list)
    finalize_contract: dict[str, Any] = field(default_factory=dict)


def _is_invoice_preview_code(code: str) -> bool:
    from app.services.email_stage import INVOICE_CLASSIFICATIONS, _effective_doc_type_code

    normalized = _effective_doc_type_code(str(code or "").strip())
    return normalized in INVOICE_CLASSIFICATIONS or normalized in _INVOICE_PREVIEW_CODES


def _apply_matching_overrides(
    item: MailStageItem,
    *,
    entity_kind: str | None,
    prematch_entity_id: str | None,
    prematch_label: str | None,
    prematch_contact_id: str | None,
    mail_classification: str | None,
) -> None:
    if entity_kind:
        item.entity_kind = entity_kind
    if prematch_entity_id:
        item.prematch_entity_id = prematch_entity_id
    if prematch_label:
        item.prematch_label = prematch_label
    reasons = dict(item.matching_reasons or {})
    if prematch_contact_id:
        reasons["prematch_contact_id"] = prematch_contact_id
    if mail_classification:
        reasons["mail_classification"] = mail_classification
    if reasons:
        item.matching_reasons = reasons


def _merge_user_fields(prefill: dict[str, Any], user_fields: dict[str, Any] | None) -> dict[str, Any]:
    from app.services.email_stage import _has_prefill_value

    merged = dict(prefill or {})
    for key, value in dict(user_fields or {}).items():
        if _has_prefill_value(value):
            merged[key] = value
    return merged


def _preview_dict_to_result(doc_code: str, preview: dict[str, Any], *, source: str) -> DocumentPreviewResult:
    prefill = dict(preview.get("prefill") or {})
    finalize = dict(preview.get("finalize_contract") or {})
    return DocumentPreviewResult(
        document_type_code=doc_code,
        prefill=prefill,
        field_meta=dict(preview.get("field_meta") or {}),
        required_missing=list(preview.get("required_missing") or []),
        validation_flags=list(preview.get("validation_flags") or []),
        classification_source=str(preview.get("classification_source") or source),
        fillable_count=int(preview.get("fillable_count") or 0),
        fillable_total=int(preview.get("fillable_total") or 0),
        commit_eligible=bool(preview.get("commit_eligible")),
        edge_case_report=dict(preview.get("edge_case_report") or {}),
        blocking_reasons=list(finalize.get("blocking_reasons") or []),
        finalize_contract=finalize,
    )


def _materialize_committed_context(
    db: Session,
    *,
    target,
    request: DocumentPreviewRequest,
) -> tuple[MailStageItem, MailStageAttachment]:
    from app.services.email_stage import _effective_doc_type_code

    invoice_row = target.invoice_row
    sender_email = str(target.sender_email or "").strip() or None
    if not sender_email and invoice_row is not None:
        sender_email = str(getattr(invoice_row, "sender_email", None) or "").strip() or None
    sender_name = str(target.sender_name or "").strip() or None
    if not sender_name and invoice_row is not None:
        sender_name = str(
            getattr(invoice_row, "sender_name", None) or getattr(invoice_row, "sender_company", None) or ""
        ).strip() or None

    resolved_entity_kind = str(request.entity_kind or "").strip() or None
    if not resolved_entity_kind and invoice_row is not None:
        resolved_entity_kind = str(getattr(invoice_row, "sender_type", None) or "").strip() or None
    resolved_entity_kind = resolved_entity_kind or "unknown"

    resolved_prematch_id = str(request.prematch_entity_id or "").strip() or None
    if not resolved_prematch_id and invoice_row is not None:
        resolved_prematch_id = str(getattr(invoice_row, "sender_reference_id", None) or "").strip() or None

    resolved_prematch_label = str(request.prematch_label or "").strip() or None
    if not resolved_prematch_label and invoice_row is not None:
        resolved_prematch_label = str(
            getattr(invoice_row, "sender_company", None) or getattr(invoice_row, "sender_name", None) or ""
        ).strip() or None

    text_orig = str(request.text_original or target.text_original or "").strip()
    text_de = str(request.text_german or target.text_german or text_orig or "").strip()
    features: dict[str, Any] = {
        "invoices_text_original": text_orig,
        "invoice_text_german": text_de,
        "translation_text_de": text_de,
    }

    content_hash = str(target.content_hash or "").strip() or uuid4().hex
    storage_path = str(target.file_path or "").strip() or f"reclassify://{content_hash}"
    filename = str(target.filename or "").strip() or "document.pdf"
    doc_code = _effective_doc_type_code(request.document_type_code or "supplier_invoice")

    item = MailStageItem(
        mailbox="reclassify@local",
        message_id=f"reclassify-{uuid4()}",
        sender_email=sender_email,
        sender_name=sender_name,
        subject=target.subject,
        body_preview=target.body_preview,
        classification_type=doc_code,
        entity_kind=resolved_entity_kind,
        prematch_entity_id=resolved_prematch_id,
        prematch_label=resolved_prematch_label,
    )
    _apply_matching_overrides(
        item,
        entity_kind=resolved_entity_kind,
        prematch_entity_id=resolved_prematch_id,
        prematch_label=resolved_prematch_label,
        prematch_contact_id=request.prematch_contact_id,
        mail_classification=request.mail_classification,
    )
    db.add(item)
    db.flush()
    att = MailStageAttachment(
        mail_stage_item_id=item.id,
        attachment_name=filename,
        mime_type=target.mime_type,
        ocr_text=text_orig or None,
        ocr_status="done" if text_orig else "queued",
        text_is_empty=not bool(text_orig),
        storage_path=storage_path,
        file_hash=content_hash,
        extracted_classification=doc_code,
        extracted_features=features,
    )
    db.add(att)
    db.flush()
    return item, att


def _run_preview_for_item_att(
    item: MailStageItem,
    att: MailStageAttachment,
    *,
    doc_code: str,
    user_fields: dict[str, Any] | None,
    allow_llm_fallback: bool,
) -> DocumentPreviewResult:
    from app.services.email_stage import (
        INVOICE_CLASSIFICATIONS,
        _effective_doc_type_code,
        build_attachment_document_preview,
        build_attachment_invoice_preview,
    )

    effective_code = _effective_doc_type_code(doc_code or att.extracted_classification or item.classification_type)
    if effective_code in INVOICE_CLASSIFICATIONS or _is_invoice_preview_code(effective_code):
        preview = build_attachment_invoice_preview(item, att, allow_llm_fallback=allow_llm_fallback)
        source = "build_attachment_invoice_preview"
    else:
        preview = build_attachment_document_preview(item, att)
        source = "build_attachment_document_preview"
    prefill = _merge_user_fields(dict(preview.get("prefill") or {}), user_fields)
    preview = dict(preview)
    preview["prefill"] = prefill
    return _preview_dict_to_result(effective_code, preview, source=source)


def run_document_preview(db: Session, request: DocumentPreviewRequest) -> DocumentPreviewResult:
    from app.services.email_stage import _effective_doc_type_code

    doc_code = _effective_doc_type_code(request.document_type_code)

    if request.scope == "stage-attachment":
        att = db.get(MailStageAttachment, request.target_id)
        if att is None or att.deleted_at is not None:
            raise ValueError("stage_attachment_not_found")
        item = db.get(MailStageItem, att.mail_stage_item_id)
        if item is None or item.deleted_at is not None:
            raise ValueError("stage_item_not_found")
        _apply_matching_overrides(
            item,
            entity_kind=request.entity_kind,
            prematch_entity_id=request.prematch_entity_id,
            prematch_label=request.prematch_label,
            prematch_contact_id=request.prematch_contact_id,
            mail_classification=request.mail_classification,
        )
        att.extracted_classification = doc_code
        db.flush()
        return _run_preview_for_item_att(
            item,
            att,
            doc_code=doc_code,
            user_fields=request.user_fields,
            allow_llm_fallback=request.allow_llm_fallback,
        )

    target = load_reclassify_target(db, scope="committed-document", target_id=request.target_id)
    with db.begin_nested():
        item, att = _materialize_committed_context(db, target=target, request=request)
        return _run_preview_for_item_att(
            item,
            att,
            doc_code=doc_code,
            user_fields=request.user_fields,
            allow_llm_fallback=request.allow_llm_fallback,
        )


def preview_result_to_stage_response(
    attachment_id: UUID | str,
    result: DocumentPreviewResult,
) -> dict[str, Any]:
    return {
        "attachment_id": str(attachment_id),
        "document_type_code": result.document_type_code,
        "prefill": result.prefill,
        "field_meta": result.field_meta,
        "required_missing": result.required_missing,
        "validation_flags": result.validation_flags,
        "classification_source": result.classification_source,
        "cache_hit": False,
        "fillable_count": result.fillable_count,
        "fillable_total": result.fillable_total,
        "commit_eligible": result.commit_eligible,
        "edge_case_report": result.edge_case_report,
        "blocking_reasons": result.blocking_reasons,
    }


__all__ = [
    "DocumentPreviewRequest",
    "DocumentPreviewResult",
    "PreviewScope",
    "preview_result_to_stage_response",
    "run_document_preview",
]
