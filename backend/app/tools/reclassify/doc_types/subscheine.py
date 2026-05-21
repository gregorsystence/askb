"""Subschein / certificate doc-type reclassification hooks."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.services.matchers.types import Decision
from app.tools.reclassify.targets import ReclassifyTarget

DOC_TYPE_CODES = {
    "a1_certificate",
    "stapler_certificate",
    "lift_certificate",
    "welder_certificate",
    "insurance_certificate",
    "tax_certificate",
    "subschein",
    "certificate",
    "pass",
    "nachweis",
    "first_aid_certificate",
}

FIELD_SCHEMA: list[dict[str, Any]] = [
    {"key": "document_number", "label": "Schein-Nr.", "type": "text"},
    {"key": "issuer_name", "label": "Aussteller", "type": "text"},
    {"key": "issue_date", "label": "Ausstellungsdatum", "type": "date"},
    {"key": "valid_from", "label": "Gültig ab", "type": "date"},
    {"key": "valid_until", "label": "Gültig bis", "type": "date"},
    {"key": "notes", "label": "Notizen", "type": "text"},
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
    from app.services.email_stage import apply_stage_item_action, update_stage_item

    item = target.stage_item
    att = target.stage_attachment
    if item is None:
        raise ValueError("stage_target_required")

    update_stage_item(
        db,
        item_id=item.id,
        patch={
            "classification_type": document_type_code,
            "entity_kind": entity_kind or item.entity_kind,
            "prematch_entity_id": prematch_entity_id,
            "prematch_label": prematch_label,
        },
    )
    fields = {**dict(decision.accepted_fields or {}), **dict(user_fields or {})}
    if att is not None:
        apply_stage_item_action(
            db,
            item_id=item.id,
            action_type="upsert_document_metadata",
            payload={
                "attachment_id": str(att.id),
                **fields,
            },
        )
    return {"scope": "stage-attachment", "item_id": str(item.id), "attachment_id": str(att.id) if att else None}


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
    document = target.document_row
    if document is None:
        raise ValueError("committed_document_required")

    doc_type_id = target.resolve_document_type_id(db, document_type_code)
    if doc_type_id:
        document.document_type_id = doc_type_id
    fields = {**dict(decision.accepted_fields or {}), **dict(user_fields or {})}
    if fields.get("valid_from") and hasattr(document, "valid_from"):
        document.valid_from = fields.get("valid_from")
    if fields.get("valid_until") and hasattr(document, "valid_until"):
        document.valid_until = fields.get("valid_until")
    if fields.get("document_number") and hasattr(document, "reference_no"):
        document.reference_no = fields.get("document_number")
    if fields.get("notes") and hasattr(document, "notes"):
        document.notes = fields.get("notes")
    if target.text_original:
        document.ocr_text = target.text_original
    if target.text_german:
        document.translation_text_de = target.text_german
    if prematch_entity_id and entity_kind == "subunternehmer":
        from uuid import UUID

        document.owner_kind = "contractor"
        document.owner_id = UUID(prematch_entity_id)
    db.flush()
    return {"scope": "committed-document", "document_id": str(document.id)}
