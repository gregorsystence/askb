"""Mail and attachment matching preview builders."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document import DocumentType
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services.doc_type_registry import normalize_doc_type_code, resolve_storage_data_table
from app.services.matchers.email_bool import build_mail_matching_preview


def _invoice_mandant_from_cached_preview(cached_invoice: dict) -> tuple[str | None, str | None, str]:
    """Resolve mandant recipient match from cached invoice preview (incl. legacy caches)."""
    if not cached_invoice:
        return None, None, "pending"
    mandant_match = dict(cached_invoice.get("mandant_match") or {})
    mandant_id = str(mandant_match.get("mandant_id") or "").strip()
    if mandant_id:
        label = str(mandant_match.get("company_name") or mandant_match.get("label") or "").strip() or None
        return mandant_id, label, "match"
    field_meta = dict(cached_invoice.get("field_meta") or {})
    prefill = dict(cached_invoice.get("prefill") or {})
    mandant_sources = frozenset({"db_mandant", "db_mandant_validated"})
    mandant_hits = 0
    label: str | None = None
    for key, meta in field_meta.items():
        if not str(key).startswith("recipient_"):
            continue
        source = str((meta or {}).get("source") or "").lower()
        if source not in mandant_sources:
            continue
        value = str(prefill.get(key) or "").strip()
        if value or str((meta or {}).get("validation_state") or "") == "filled":
            mandant_hits += 1
            if key == "recipient_company" and value:
                label = value
    if mandant_hits >= 2:
        if not label:
            label = str(prefill.get("recipient_company") or "").strip() or None
        return None, label, "match"
    return None, None, "no_match"


def _doc_type_label_de(db: Session, code: str | None) -> str | None:
    effective = normalize_doc_type_code(code or "")
    if not effective:
        return None
    label = db.execute(
        select(DocumentType.label_de)
        .where(DocumentType.code == effective, DocumentType.deleted_at.is_(None))
        .limit(1)
    ).scalar_one_or_none()
    return str(label) if label else effective


def _prematch_contact_type(entity_kind: str | None) -> str | None:
    kind = str(entity_kind or "").strip().lower()
    mapping = {
        "subunternehmer": "subunternehmerkontakt",
        "lieferant": "lieferantenkontakt",
        "mandant": "mandantenkontakt",
        "kunde": "kundenkontakt",
    }
    return mapping.get(kind)


def build_attachment_matching_preview(
    db: Session,
    *,
    item: MailStageItem,
    attachment: MailStageAttachment,
) -> dict[str, Any]:
    mail_row = build_mail_matching_preview(db, item=item)
    features = dict(attachment.extracted_features or {})
    code = str(
        features.get("classification_hint")
        or attachment.extracted_classification
        or item.classification_type
        or ""
    ).strip()
    target = resolve_storage_data_table(db, code) if code else None
    allowed_tables = {
        "documents",
        "documents_invoices",
        "documents_invoices_attachments",
        "documents_contracts",
        "documents_orders",
        "documents_timesheets",
        "documents_bank_statements",
        "documents_projects",
    }
    doc_ok = bool(code and target in allowed_tables)
    att_features = dict(attachment.extracted_features or {})
    # Per-attachment entity override takes precedence over mail-item entity.
    entity_kind = str(att_features.get("override_entity_kind") or item.entity_kind or "")
    prematch_entity_id = att_features.get("override_prematch_entity_id") or item.prematch_entity_id
    prematch_label = att_features.get("override_prematch_label") or item.prematch_label
    reasons = dict(item.matching_reasons or {})
    prematch_contact_id = reasons.get("prematch_contact_id") or reasons.get("mandant_contact_id")
    field_status = {
        "entity_kind": mail_row["field_status"].get("entity_kind", "no_match"),
        "prematch_entity_id": "match" if prematch_entity_id else "no_match",
        "prematch_contact_id": mail_row["field_status"].get("prematch_contact_id", "pending"),
        "document_classification": "match" if doc_ok else ("pending" if not code else "no_match"),
    }
    invoice_mandant_id: str | None = None
    invoice_mandant_label: str | None = None
    is_invoice_doc = target in {"documents_invoices", "documents_invoices_attachments"}
    if is_invoice_doc:
        cached_invoice = dict(features.get("invoice_preview_cached") or {})
        invoice_mandant_id, invoice_mandant_label, mandant_status = _invoice_mandant_from_cached_preview(
            cached_invoice,
        )
        field_status["invoice_recipient_mandant_id"] = mandant_status
    label_de = _doc_type_label_de(db, code) if code else None
    override_ek = att_features.get("override_entity_kind")
    override_pid = att_features.get("override_prematch_entity_id")
    return {
        "attachment_id": str(attachment.id),
        "entity_kind": entity_kind or None,
        "prematch_entity_id": str(prematch_entity_id) if prematch_entity_id else None,
        "prematch_entity_label": prematch_label,
        "override_entity_kind": override_ek or None,
        "override_prematch_entity_id": str(override_pid) if override_pid else None,
        "prematch_contact_id": prematch_contact_id,
        "prematch_contact_label": reasons.get("prematch_contact_label"),
        "document_classification": code or None,
        "document_classification_label": label_de,
        "document_classification_target_table": target,
        "invoice_mandant_id": invoice_mandant_id,
        "invoice_mandant_label": invoice_mandant_label,
        "field_status": field_status,
    }
