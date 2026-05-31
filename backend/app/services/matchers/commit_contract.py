"""Modular contract commit handler (symmetry with commit_for_doctype).

Persists a single contract attachment into ``documents_contracts`` carrying the
contract subtype, the resolved parties (mandant_id + sender_type/sender_reference_id),
the signature status, the contract value breakdown and the full text (DE + original).
Resolves the contract hierarchy (amendment -> parent contract via shared project /
contract number) and runs active supersede (a signed copy marks the matching unsigned
copy as superseded). Routed via ``commit_route.commit_for_doctype``.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_contract import DocumentContract
from app.services import document_typed_storage
from app.services.matchers.commit_types import CommitResult, CommitTarget
from app.services.matchers.types import Decision

_UUID_RE = re.compile(r"^[0-9a-fA-F-]{36}$")

_CONTRACT_SUBTYPE_CODES = {
    "werkvertrag",
    "rahmenvertrag",
    "nda",
    "contract_amendment",
    "equipmentliste",
    "ehs_terms",
    "agb_subcontractor",
    "workpackage",
}

_COLUMN_KEYS = (
    "contract_number",
    "contract_part",
    "contract_date",
    "contract_until",
    "contract_name",
    "contract_subtype",
    "project_number",
    "signature_status",
    "signature_source",
    "party_bucket",
    "value_net_euro",
    "value_vat_percent",
    "value_vat_euro",
    "value_gross_euro",
)
_REF_KEYS = ("mandant_id", "sender_type", "sender_reference_id")


def _safe_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _merged_fields(decision: Decision | None, user_fields: dict[str, Any] | None) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    if decision is not None:
        merged.update(decision.accepted_fields or {})
    if user_fields:
        merged.update({k: v for k, v in user_fields.items() if v is not None})
    return merged


def _commit_gate(fields: dict[str, Any], target: CommitTarget) -> tuple[bool, list[str]]:
    blocking: list[str] = []
    if not (target.content_hash and str(target.content_hash).strip()):
        blocking.append("content_hash_required")
    # A contract is identified by a subtype plus an identifier (contract or project number).
    if not str(fields.get("contract_subtype") or "").strip():
        blocking.append("contract_subtype_required")
    has_identifier = bool(
        str(fields.get("contract_number") or "").strip() or str(fields.get("project_number") or "").strip()
    )
    if not has_identifier:
        blocking.append("contract_or_project_number_required")
    return (not blocking), blocking


def _find_parent_contract(
    db: Session,
    *,
    project_number: str | None,
    contract_number: str | None,
    exclude_id: UUID | None,
) -> DocumentContract | None:
    """Amendment -> main contract via shared project/order number (or contract number)."""
    keys = [k for k in (project_number, contract_number) if k and str(k).strip()]
    if not keys:
        return None
    for key in keys:
        token = str(key).strip()
        stmt = (
            select(DocumentContract)
            .where(
                DocumentContract.deleted_at.is_(None),
                DocumentContract.is_superseded.is_(False),
                (DocumentContract.project_number == token) | (DocumentContract.contract_number == token),
            )
            .order_by(DocumentContract.created_at.asc())
        )
        for row in db.execute(stmt).scalars().all():
            if exclude_id is not None and row.id == exclude_id:
                continue
            # The parent is a non-amendment contract sharing the identifier.
            if str(row.contract_subtype or "") != "contract_amendment":
                return row
    return None


def _run_supersede(db: Session, *, signed_row: DocumentContract) -> int:
    """A signed contract marks the matching unsigned copies as superseded."""
    if str(signed_row.signature_status or "") != "signed":
        return 0
    match_keys = [k for k in (signed_row.contract_number, signed_row.project_number) if k and str(k).strip()]
    if not match_keys:
        return 0
    conds = []
    for key in match_keys:
        token = str(key).strip()
        conds.append((DocumentContract.contract_number == token) | (DocumentContract.project_number == token))
    combined = conds[0]
    for extra in conds[1:]:
        combined = combined | extra
    stmt = select(DocumentContract).where(
        DocumentContract.deleted_at.is_(None),
        DocumentContract.id != signed_row.id,
        DocumentContract.contract_subtype == signed_row.contract_subtype,
        DocumentContract.is_superseded.is_(False),
        combined,
    )
    superseded = 0
    for row in db.execute(stmt).scalars().all():
        if str(row.signature_status or "") == "signed":
            continue
        row.is_superseded = True
        row.superseded_by_id = signed_row.id
        row.superseded_at = datetime.now(timezone.utc)
        superseded += 1
    if superseded:
        db.flush()
    return superseded


def commit_contract_document(
    db: Session,
    *,
    doc_type_code: str,
    decision: Decision | None,
    target: CommitTarget,
    user_fields: dict[str, Any] | None = None,
) -> CommitResult:
    fields = _merged_fields(decision, user_fields)
    extra = dict(target.extra or {})

    # Default the subtype from the doc_type_code when the matcher did not set it.
    if not str(fields.get("contract_subtype") or "").strip() and doc_type_code in _CONTRACT_SUBTYPE_CODES:
        fields["contract_subtype"] = doc_type_code

    ok, blocking = _commit_gate(fields, target)
    if not ok:
        return CommitResult(status="blocked", message=";".join(blocking), skipped=True)

    payload: dict[str, Any] = {
        "storage_data_table": "documents_contracts",
        "original_filename": target.original_filename,
        "mime_type": target.mime_type,
        "size_bytes": target.size_bytes,
        "content_hash": str(target.content_hash).strip(),
        # Full text: original (source language incl. Polish) + German translation.
        "document_text_original": fields.get("document_text_original") or target.ocr_text,
        "file_path": target.file_path,
    }
    if fields.get("document_text_german") is not None:
        payload["document_text_german"] = fields.get("document_text_german")
    if target.file_path:
        from pathlib import Path

        payload["new_filename"] = Path(str(target.file_path)).name

    for key in _COLUMN_KEYS:
        if fields.get(key) is not None:
            payload[key] = fields.get(key)
    for key in _REF_KEYS:
        if fields.get(key) is not None:
            payload[key] = fields.get(key)
        elif extra.get(key) is not None:
            payload[key] = extra.get(key)
    for key in ("mailbox", "message_id_o365"):
        if extra.get(key) is not None:
            payload[key] = extra.get(key)
    if fields.get("notes") is not None:
        payload["notes"] = fields.get("notes")

    # Hierarchy: link an amendment to its parent contract (shared project/contract number).
    project_number = str(fields.get("project_number") or "").strip() or None
    contract_number = str(fields.get("contract_number") or "").strip() or None
    parent_id = str(fields.get("parent_contract_id") or "").strip()
    if not parent_id and str(fields.get("contract_subtype") or "") == "contract_amendment":
        parent = _find_parent_contract(
            db, project_number=project_number, contract_number=contract_number, exclude_id=None
        )
        if parent is not None:
            payload["parent_contract_id"] = str(parent.id)
    elif parent_id:
        payload["parent_contract_id"] = parent_id

    source_stage_item_id = getattr(target.stage_item, "id", None)
    source_email_id = extra.get("source_email_id")
    row = document_typed_storage.upsert_contract_by_storage_payload(
        db,
        payload=payload,
        source_stage_item_id=source_stage_item_id,
        source_email_id=UUID(str(source_email_id)) if source_email_id and _UUID_RE.match(str(source_email_id)) else None,
    )

    superseded = _run_supersede(db, signed_row=row)

    return CommitResult(
        status="committed",
        document_id=row.id,
        message=f"contract_committed:{doc_type_code}",
        details={
            "contract_subtype": payload.get("contract_subtype"),
            "signature_status": payload.get("signature_status"),
            "party_bucket": payload.get("party_bucket"),
            "parent_contract_id": payload.get("parent_contract_id"),
            "superseded_count": superseded,
        },
    )


__all__ = ["commit_contract_document"]
