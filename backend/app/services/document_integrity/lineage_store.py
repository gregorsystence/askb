"""Version lineage stored in invoice notes JSON."""
from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_invoice import DocumentInvoice
from app.services.document_integrity.content_matcher import build_version_group_key


def _parse_notes(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _dump_notes(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def link_version(
    db: Session,
    *,
    row: DocumentInvoice,
    version_group_id: str,
    supersedes_id: UUID | None = None,
    integrity_class: str = "version_lineage",
) -> DocumentInvoice:
    notes = _parse_notes(row.notes)
    notes["version_group_id"] = version_group_id
    notes["integrity_class"] = integrity_class
    if supersedes_id is not None:
        notes["supersedes_id"] = str(supersedes_id)
    existing_nos = [
        int(_parse_notes(r.notes).get("version_no") or 0)
        for r in db.execute(
            select(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None))
        ).scalars()
        if _parse_notes(r.notes).get("version_group_id") == version_group_id
    ]
    notes["version_no"] = max(existing_nos, default=0) + 1
    row.notes = _dump_notes(notes)
    db.flush()
    return row


def link_version_pair(
    db: Session,
    *,
    new_row: DocumentInvoice,
    prior_row: DocumentInvoice,
    business_key: str | None,
) -> str:
    group_id = build_version_group_key(business_key) or str(new_row.id)
    link_version(db, row=prior_row, version_group_id=group_id, integrity_class="version_lineage")
    link_version(db, row=new_row, version_group_id=group_id, supersedes_id=prior_row.id)
    return group_id
