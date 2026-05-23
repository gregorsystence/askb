"""Invoice doc-type reclassification hooks."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.services.matchers.types import Decision
from app.tools.reclassify.targets import ReclassifyTarget

DOC_TYPE_CODES = {
    "supplier_invoice",
    "subcontractor_invoice",
    "invoice",
    "rechnung",
    "faktura",
}

FIELD_SCHEMA: list[dict[str, Any]] = [
    {"key": "invoice_nr", "label": "Rechnungsnummer", "type": "text"},
    {"key": "invoice_date", "label": "Rechnungsdatum", "type": "date"},
    {"key": "sender_company", "label": "Absender Firma", "type": "text"},
    {"key": "sender_name", "label": "Absender Name", "type": "text"},
    {"key": "sender_email", "label": "Absender E-Mail", "type": "text"},
    {"key": "value_net_euro", "label": "Netto", "type": "money"},
    {"key": "value_gross_euro", "label": "Brutto", "type": "money"},
    {"key": "value_vat_euro", "label": "MwSt", "type": "money"},
    {"key": "currency", "label": "Währung", "type": "text"},
]


def persist_stage(
    db: Session,
    *,
    target: ReclassifyTarget,
    decision: Decision,
    user_fields: dict[str, Any] | None,
    document_type_code: str,
    entity_kind: str | None,
    prematch_entity_id: str | None,
    prematch_label: str | None,
) -> dict[str, Any]:
    from app.services.email_stage import update_stage_attachment, update_stage_item, upsert_invoice_for_stage_attachment

    item = target.stage_item
    att = target.stage_attachment
    if item is None or att is None:
        raise ValueError("stage_target_required")

    entity_patch: dict[str, Any] = {}
    if entity_kind:
        entity_patch["entity_kind"] = entity_kind
    if prematch_entity_id is not None:
        entity_patch["prematch_entity_id"] = prematch_entity_id
    if prematch_label is not None:
        entity_patch["prematch_label"] = prematch_label
    if entity_patch:
        update_stage_item(db, item_id=item.id, patch=entity_patch)

    update_stage_attachment(
        db,
        attachment_id=att.id,
        patch={"extracted_classification": document_type_code},
    )
    payload = {**dict(decision.accepted_fields or {}), **dict(user_fields or {})}
    out = upsert_invoice_for_stage_attachment(db, attachment_id=att.id, payload=payload)
    return {"scope": "stage-attachment", "attachment_id": str(att.id), **out}


def persist_committed(
    db: Session,
    *,
    target: ReclassifyTarget,
    decision: Decision,
    user_fields: dict[str, Any] | None,
    document_type_code: str,
    entity_kind: str | None,
    prematch_entity_id: str | None,
    prematch_label: str | None,
) -> dict[str, Any]:
    from app.services import document_invoices as document_invoices_service

    invoice = target.invoice_row
    document = target.document_row
    if invoice is not None:
        payload = {**dict(decision.accepted_fields or {}), **dict(user_fields or {})}
        if document is not None:
            row = document_invoices_service.upsert_invoice_by_document_id(
                db,
                document_id=document.id,
                payload=payload,
            )
        else:
            row = invoice
            for key, value in payload.items():
                if hasattr(row, key) and value is not None:
                    setattr(row, key, value)
        db.flush()
        return {"scope": "committed-document", "invoice_id": str(row.id), "document_id": str(row.document_id or "")}

    if document is None:
        raise ValueError("committed_target_required")

    doc_type_id = target.resolve_document_type_id(db, document_type_code)
    if doc_type_id:
        document.document_type_id = doc_type_id
    if target.text_original:
        document.ocr_text = target.text_original
    if target.text_german:
        document.translation_text_de = target.text_german
    db.flush()
    return {"scope": "committed-document", "document_id": str(document.id)}
