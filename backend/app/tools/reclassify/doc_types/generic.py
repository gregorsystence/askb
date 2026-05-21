"""Generic / fallback doc-type reclassification hooks."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.services.matchers.types import Decision
from app.tools.reclassify.doc_types import subscheine
from app.tools.reclassify.targets import ReclassifyTarget

DOC_TYPE_CODES = {"other", "other_proof", "su_scheine", "generic"}

FIELD_SCHEMA: list[dict[str, Any]] = [
    {"key": "document_number", "label": "Dokumentnummer", "type": "text"},
    {"key": "issuer_name", "label": "Aussteller", "type": "text"},
    {"key": "issue_date", "label": "Datum", "type": "date"},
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
    return subscheine.persist_stage(
        db,
        target=target,
        decision=decision,
        user_fields=user_fields,
        document_type_code=document_type_code,
        entity_kind=entity_kind,
        prematch_entity_id=prematch_entity_id,
        prematch_label=prematch_label,
    )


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
    return subscheine.persist_committed(
        db,
        target=target,
        decision=decision,
        user_fields=user_fields,
        document_type_code=document_type_code,
        entity_kind=entity_kind,
        prematch_entity_id=prematch_entity_id,
        prematch_label=prematch_label,
    )
