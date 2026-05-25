"""Adapter from MailStageItem ORM rows to split classification DTOs.

mailstage-master-konsolidiert Sprint 3
--------------------------------------

This adapter projects the dense, flag-rich MailStageItem/MailStageAttachment
shape into purpose-split DTOs:
    EmailClassificationDTO, DocumentClassificationDTO,
    InvoiceClassificationDTO, CertificateClassificationDTO

The adapter is read-only; persistence stays on the existing models. It powers
the new `/mail-stage/items/{id}/classification-bundle` endpoint and is the
single source of truth for what the Inline-Workspace UI consumes.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.schemas.classification_dtos import (
    BoolDecisionNodeDTO,
    CertificateClassificationDTO,
    ClassificationBundleDTO,
    DocumentClassificationDTO,
    EmailClassificationDTO,
    InvoiceClassificationDTO,
)


_INVOICE_DOC_TYPES = {"supplier_invoice", "subcontractor_invoice"}
_CERTIFICATE_DOC_TYPES = {
    "a1_certificate",
    "stapler_certificate",
    "lift_certificate",
    "welder_certificate",
    "insurance_certificate",
    "tax_certificate",
    "first_aid_certificate",
    "trade_registration",
    # Document-type codes (symmetry with subscheine_bool._DOC_CODE_TO_CERT_TYPE)
    "a1",
    "forklift_license",
    "lift_platform_license",
    "welder_pass",
    "insurance",
    "other_proof",
}


def _safe_str(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _safe_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (ValueError, TypeError):
        return None


def _safe_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError):
        return None


def _node_list(features: dict[str, Any]) -> list[BoolDecisionNodeDTO]:
    nodes = []
    raw = features.get("bool_decision_nodes")
    if isinstance(raw, list):
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            try:
                nodes.append(BoolDecisionNodeDTO.model_validate(entry))
            except Exception:
                continue
    return nodes


def build_email_dto(item: MailStageItem) -> EmailClassificationDTO:
    features = dict(getattr(item, "extracted_features", {}) or {})
    return EmailClassificationDTO(
        item_id=str(item.id),
        mailbox=str(item.mailbox or ""),
        message_id=str(item.message_id or ""),
        subject=_safe_str(item.subject),
        sender_email=_safe_str(item.sender_email),
        sender_name=_safe_str(item.sender_name),
        received_at=item.received_at,
        classification_type=_safe_str(item.classification_type),
        classification_label_de=_safe_str(getattr(item, "classification_label_de", None)),
        entity_kind=_safe_str(item.entity_kind),
        prematch_entity_id=_safe_str(item.prematch_entity_id),
        prematch_label=_safe_str(item.prematch_label),
        prematch_reason=_safe_str(item.prematch_reason),
        matching_status=_safe_str(item.matching_status),
        matching_score=_safe_float(item.matching_score),
        processing_state=_safe_str(item.processing_state),
        source_folder_id=_safe_str(item.source_folder_id),
        source_folder_name=_safe_str(item.source_folder_name),
        source_folder_path=_safe_str(item.source_folder_path),
        direction=_safe_str(
            dict(getattr(item, "matching_reasons", None) or {}).get("mail_direction")
        ),
        is_ready_for_stage_list=bool(getattr(item, "is_ready_for_stage_list", False)),
        stage_processing_status=_safe_str(getattr(item, "stage_processing_status", None)),
        stage_ready_reason_codes=list(getattr(item, "stage_ready_reason_codes", []) or []),
        nodes=_node_list(features),
    )


def build_document_dto(att: MailStageAttachment, *, item: MailStageItem) -> DocumentClassificationDTO:
    features = dict(getattr(att, "extracted_features", {}) or {})
    classification = (
        _safe_str(features.get("classification_hint"))
        or _safe_str(att.extracted_classification)
        or _safe_str(item.classification_type)
        or "other"
    )
    return DocumentClassificationDTO(
        attachment_id=str(att.id),
        item_id=str(item.id),
        doc_type_code=classification,
        doc_type_label_de=_safe_str(features.get("classification_label_de")),
        storage_data_table=_safe_str(features.get("storage_data_table")),
        mime_type=_safe_str(att.mime_type),
        attachment_name=_safe_str(att.attachment_name),
        text_is_empty=bool(att.text_is_empty),
        ocr_status=str(att.ocr_status or "queued"),
        accepted_fields=dict(features.get("accepted_fields") or {}),
        rejected_fields=dict(features.get("rejected_fields") or {}),
        rejection_reasons={k: list(v) for k, v in (features.get("rejection_reasons") or {}).items()},
        blocking_reasons=[],
        validation_flags=list(features.get("validation_flags") or features.get("analysis_flags") or []),
        required_missing=[],
        nodes=_node_list(features),
        llm_used=bool(features.get("llm_used") or features.get("classification_source") == "llm_proposal_fallback"),
        llm_revalidated=bool(features.get("llm_revalidated")),
    )


def build_invoice_dto(att: MailStageAttachment, *, item: MailStageItem) -> InvoiceClassificationDTO | None:
    features = dict(getattr(att, "extracted_features", {}) or {})
    classification = (
        _safe_str(features.get("classification_hint"))
        or _safe_str(att.extracted_classification)
        or _safe_str(item.classification_type)
    )
    if classification not in _INVOICE_DOC_TYPES:
        return None
    invoice_preview = dict(features.get("invoice_preview_cached") or {})
    dup_preview = dict(invoice_preview.get("invoice_duplicate_preview") or features.get("invoice_duplicate_preview") or {})
    finalize_contract = dict(invoice_preview.get("finalize_contract") or {})
    accepted = dict(finalize_contract.get("accepted_fields") or {})
    prefill = dict(invoice_preview.get("prefill") or {})
    currency = (
        _safe_str(accepted.get("currency"))
        or _safe_str(prefill.get("currency"))
        or _safe_str(features.get("currency"))
        or "EUR"
    )
    return InvoiceClassificationDTO(
        attachment_id=str(att.id),
        item_id=str(item.id),
        invoice_nr=_safe_str(accepted.get("invoice_nr") or features.get("invoice_nr") or prefill.get("invoice_nr")),
        invoice_date=_safe_date(accepted.get("invoice_date") or features.get("invoice_date_hint") or prefill.get("invoice_date")),
        invoice_date_source=_safe_str(features.get("invoice_date_source")),
        invoice_date_confidence=_safe_float(features.get("invoice_date_confidence")),
        invoice_date_ambiguous=bool(features.get("invoice_date_ambiguous")) if features.get("invoice_date_ambiguous") is not None else None,
        value_net_euro=_safe_float(accepted.get("value_net_euro") if accepted.get("value_net_euro") is not None else prefill.get("value_net_euro")),
        value_vat_euro=_safe_float(accepted.get("value_vat_euro") if accepted.get("value_vat_euro") is not None else prefill.get("value_vat_euro")),
        value_vat_percent=_safe_float(accepted.get("value_vat_percent") if accepted.get("value_vat_percent") is not None else prefill.get("value_vat_percent")),
        value_gross_euro=_safe_float(accepted.get("value_gross_euro") if accepted.get("value_gross_euro") is not None else prefill.get("value_gross_euro")),
        currency=currency,
        tax_exchange=_safe_str(accepted.get("tax_exchange")),
        tax_id=_safe_str(accepted.get("tax_id")),
        sender_company=_safe_str(accepted.get("sender_company")),
        sender_country=_safe_str(accepted.get("sender_country")),
        recipient_company=_safe_str(accepted.get("recipient_company")),
        recipient_country=_safe_str(accepted.get("recipient_country")),
        storage_data_table="documents_invoices",
        finalize_contract_complete=bool(finalize_contract.get("finalize_contract_complete")),
        is_correction=dup_preview.get("is_correction") if dup_preview.get("is_correction") is not None else None,
        duplicate_group_id=_safe_str(dup_preview.get("duplicate_group_id")),
        resolution_role=_safe_str(dup_preview.get("resolution_role")),
        resolution_score=_safe_float(dup_preview.get("resolution_score")),
        resolution_reasons=list(dup_preview.get("resolution_reasons") or []),
        invoice_correct=dup_preview.get("invoice_correct") if "invoice_correct" in dup_preview else None,
        invoice_correct_reasons=list(dup_preview.get("invoice_correct_reasons") or []),
    )


def build_certificate_dto(att: MailStageAttachment, *, item: MailStageItem) -> CertificateClassificationDTO | None:
    features = dict(getattr(att, "extracted_features", {}) or {})
    classification = (
        _safe_str(features.get("classification_hint"))
        or _safe_str(att.extracted_classification)
        or _safe_str(item.classification_type)
    )
    if not classification:
        return None
    from app.services.matchers.subscheine_bool import _DOC_CODE_TO_CERT_TYPE

    cert_type = _DOC_CODE_TO_CERT_TYPE.get(classification) or classification
    if cert_type not in _CERTIFICATE_DOC_TYPES and classification not in _CERTIFICATE_DOC_TYPES:
        return None
    cert_block = dict(features.get("certificate_preview_cached") or {})
    document_cached = dict(features.get("document_preview_cached") or {})
    prefill = dict(document_cached.get("prefill") or {})
    return CertificateClassificationDTO(
        attachment_id=str(att.id),
        item_id=str(item.id),
        cert_type=cert_type if cert_type in _CERTIFICATE_DOC_TYPES else classification,
        cert_reference_no=_safe_str(
            cert_block.get("reference_no") or prefill.get("document_number") or features.get("document_number")
        ),
        valid_from=_safe_date(cert_block.get("valid_from") or prefill.get("valid_from") or features.get("valid_from")),
        valid_until=_safe_date(
            cert_block.get("valid_until") or prefill.get("valid_until") or features.get("valid_until") or features.get("expiry_date")
        ),
        is_replacement_of_existing=bool(cert_block.get("is_replacement_of_existing")),
        replaced_document_id=_safe_str(cert_block.get("replaced_document_id")),
        storage_data_table=_safe_str(features.get("storage_data_table")),
    )


def build_classification_bundle(
    db: Session,  # noqa: ARG001  (reserved for future enrichment with masterdata)
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
) -> ClassificationBundleDTO:
    email_dto = build_email_dto(item)
    docs: list[DocumentClassificationDTO] = []
    invoices: list[InvoiceClassificationDTO] = []
    certificates: list[CertificateClassificationDTO] = []
    for att in attachments:
        docs.append(build_document_dto(att, item=item))
        inv = build_invoice_dto(att, item=item)
        if inv is not None:
            invoices.append(inv)
        cert = build_certificate_dto(att, item=item)
        if cert is not None:
            certificates.append(cert)
    return ClassificationBundleDTO(
        email=email_dto,
        documents=docs,
        invoices=invoices,
        certificates=certificates,
    )


__all__ = [
    "build_classification_bundle",
    "build_email_dto",
    "build_document_dto",
    "build_invoice_dto",
    "build_certificate_dto",
]
