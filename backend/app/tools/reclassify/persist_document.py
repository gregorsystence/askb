"""Step 4: persist reclassification results."""
from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.document_ocr_cache import DocumentReclassifyAudit
from app.services.matchers.types import Decision
from app.tools.reclassify.doc_types.registry import get_doc_type_module
from app.tools.reclassify.targets import ReclassifyTarget, Scope


def persist_reclassification(
    db: Session,
    *,
    scope: Scope,
    target: ReclassifyTarget,
    decision: Decision,
    document_type_code: str,
    entity_kind: str | None,
    prematch_entity_id: str | None,
    prematch_label: str | None,
    user_fields: dict[str, Any] | None,
    user_id: UUID | None = None,
) -> dict[str, Any]:
    module = get_doc_type_module(document_type_code)
    if scope == "stage-attachment":
        result = module.persist_stage(
            db,
            target=target,
            decision=decision,
            user_fields=user_fields,
            document_type_code=document_type_code,
            entity_kind=entity_kind,
            prematch_entity_id=prematch_entity_id,
            prematch_label=prematch_label,
        )
    else:
        result = module.persist_committed(
            db,
            target=target,
            decision=decision,
            user_fields=user_fields,
            document_type_code=document_type_code,
            entity_kind=entity_kind,
            prematch_entity_id=prematch_entity_id,
            prematch_label=prematch_label,
        )

    db.add(
        DocumentReclassifyAudit(
            scope=scope,
            source_id=target.target_id,
            target_id=UUID(str(result.get("document_id") or result.get("invoice_id") or target.target_id)),
            old_document_type_code=target.current_document_type_code,
            new_document_type_code=document_type_code,
            user_id=user_id,
            payload_snapshot={
                "accepted_fields": decision.accepted_fields,
                "user_fields": user_fields,
                "result": result,
            },
        )
    )
    db.commit()
    return result
