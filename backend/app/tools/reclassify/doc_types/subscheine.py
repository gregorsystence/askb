"""Subschein / certificate doc-type reclassification hooks."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.services.matchers.types import Decision
from app.tools.reclassify.targets import ReclassifyTarget

DOC_TYPE_CODES = {
    "a1",
    "a1_certificate",
    "stapler_certificate",
    "forklift_license",
    "lift_certificate",
    "lift_platform_license",
    "welder_certificate",
    "welder_pass",
    "insurance",
    "insurance_certificate",
    "tax_certificate",
    "subschein",
    "su_scheine",
    "certificate",
    "pass",
    "nachweis",
    "first_aid_certificate",
    "trade_registration",
    "other_proof",
}

FIELD_SCHEMA: list[dict[str, Any]] = [
    {"key": "document_number", "label": "Schein-Nr.", "type": "text"},
    {"key": "issuer_name", "label": "Aussteller", "type": "text"},
    {"key": "issue_date", "label": "Ausstellungsdatum", "type": "date"},
    {"key": "valid_from", "label": "Gültig ab", "type": "date"},
    {"key": "valid_until", "label": "Gültig bis", "type": "date"},
    {"key": "notes", "label": "Notizen", "type": "text"},
]

_NO_EXPIRY_DOC_TYPES = frozenset({"lift_platform_license", "lift_certificate", "trade_registration"})


def field_schema_for_doc_type(document_type_code: str) -> list[dict[str, Any]]:
    code = str(document_type_code or "").strip().lower()
    if code in _NO_EXPIRY_DOC_TYPES:
        return [row for row in FIELD_SCHEMA if row["key"] != "valid_until"]
    return list(FIELD_SCHEMA)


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
    from app.services.email_stage import (
        _refresh_attachment_preview_cache,
        apply_stage_item_action,
        update_stage_attachment,
        update_stage_item,
    )

    item = target.stage_item
    att = target.stage_attachment
    if item is None:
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

    if att is not None:
        update_stage_attachment(
            db,
            attachment_id=att.id,
            patch={"extracted_classification": document_type_code},
        )
    else:
        update_stage_item(
            db,
            item_id=item.id,
            patch={
                "classification_type": document_type_code,
                **entity_patch,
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
        # Rebuild the cached preview so lite serving (the Stage-1 inline form) hands off the
        # reclassified doc type + manual fields instead of the stale pre-reclassify prefill.
        db.flush()
        db.refresh(att)
        _refresh_attachment_preview_cache(db, item=item, att=att)
        db.add(att)
        db.flush()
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

    from app.services.matchers.commit_route import CommitTarget, commit_for_doctype

    result = commit_for_doctype(
        db,
        doc_type_code=document_type_code,
        decision=decision,
        target=CommitTarget(
            scope="committed",
            owner_kind=str(entity_kind or document.owner_kind or ""),
            owner_id=document.owner_id,
            file_path=document.file_path,
            original_filename=document.original_filename,
            mime_type=document.mime_type,
            size_bytes=document.size_bytes,
            content_hash=document.content_hash,
            ocr_text=target.text_original or document.ocr_text,
            notes=str((user_fields or {}).get("notes") or ""),
            extra={"manual_doc_type_lock": True},
        ),
        user_fields=user_fields,
    )
    if result.document_id and prematch_entity_id and entity_kind == "subunternehmer":
        from uuid import UUID

        document.owner_kind = "contractor"
        document.owner_id = UUID(prematch_entity_id)
    if target.text_original:
        document.ocr_text = target.text_original
    if target.text_german:
        document.translation_text_de = target.text_german
    db.flush()
    return {"scope": "committed-document", "document_id": str(document.id)}
