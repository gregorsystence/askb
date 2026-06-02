"""Commit handler for generic non-scheine documents (documents_other)."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models._base import DocumentSource, DocumentStatus, OwnerKind, ReviewStatus
from app.models.document import DocumentType
from app.models.document_other import DocumentOther
from app.services.doc_type_registry import STORAGE_OTHER, normalize_storage_table, resolve_storage_data_table
from app.services.matchers.commit_types import CommitResult, CommitTarget
from app.services.matchers.types import Decision

_VALID_OWNER_KINDS = {k.value for k in OwnerKind}


def _resolve_document_type_id(db: Session, code: str) -> UUID | None:
    row = db.execute(
        select(DocumentType.id).where(DocumentType.code == code).order_by(DocumentType.created_at.desc()).limit(1)
    ).scalar_one_or_none()
    return row


def _coerce_owner_kind(value: str | None) -> str:
    raw = str(value or "").strip().lower()
    return raw if raw in _VALID_OWNER_KINDS else OwnerKind.none.value


def _coerce_modified(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def commit_document_other(
    db: Session,
    *,
    doc_type_code: str,
    decision: Decision | None,
    target: CommitTarget,
    user_fields: dict[str, Any] | None = None,
) -> CommitResult:
    storage = normalize_storage_table(resolve_storage_data_table(db, doc_type_code))
    if storage != STORAGE_OTHER:
        return CommitResult(status="unsupported", message=f"not_documents_other:{doc_type_code}", skipped=True)

    doc_type_id = _resolve_document_type_id(db, doc_type_code)
    if not doc_type_id:
        return CommitResult(status="missing_doc_type", message=f"unknown_doc_type:{doc_type_code}", skipped=True)

    if not target.file_path or not Path(target.file_path).exists():
        return CommitResult(status="missing_file", message="file_path_missing", skipped=True)

    fields = {**dict((decision.accepted_fields if decision else {}) or {}), **dict(user_fields or {})}
    notes = str(fields.get("notes") or target.notes or "").strip() or None
    title = str(fields.get("title") or "").strip() or None
    summary = str(fields.get("summary") or "").strip() or None
    modified = _coerce_modified(fields.get("document_modified_date"))
    owner_kind = _coerce_owner_kind(target.owner_kind)
    owner_id = target.owner_id if owner_kind != OwnerKind.none.value else None

    existing = None
    if target.content_hash:
        existing = db.execute(
            select(DocumentOther)
            .where(DocumentOther.content_hash == target.content_hash, DocumentOther.deleted_at.is_(None))
            .order_by(DocumentOther.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
    if existing:
        return CommitResult(status="exists", message="duplicate_content_hash", document_id=str(existing.id))

    row = DocumentOther(
        document_type_id=doc_type_id,
        file_path=str(target.file_path),
        original_filename=target.original_filename or Path(target.file_path).name,
        mime_type=target.mime_type,
        size_bytes=target.size_bytes,
        source=DocumentSource.email.value,
        owner_kind=owner_kind,
        owner_id=owner_id,
        content_hash=target.content_hash,
        ocr_text=target.ocr_text,
        status=DocumentStatus.assigned.value,
        review_status=ReviewStatus.classified.value,
        notes=notes,
        title=title,
        summary=summary,
        document_modified_date=modified,
    )
    db.add(row)
    db.flush()

    # Decoupled taxonomy assignment (import + function call only).
    from app.services import document_taxonomy

    category_id = fields.get("category_id")
    if category_id:
        try:
            document_taxonomy.set_document_category(db, row, category_id)
        except (ValueError, AttributeError):
            row.category_id = None
    keywords = fields.get("keywords")
    if isinstance(keywords, list) and keywords:
        try:
            document_taxonomy.set_document_keywords(db, row, [str(k) for k in keywords])
        except AttributeError:
            pass
    db.flush()
    return CommitResult(status="ok", message="committed", document_id=str(row.id))
