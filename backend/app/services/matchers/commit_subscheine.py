"""Commit handler for subscheine / certificate document types."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models._base import DocumentSource, DocumentStatus, OwnerKind, ReviewStatus
from app.models.document import Document, DocumentType
from app.services.doc_type_registry import is_subscheine_code, normalize_doc_type_code
from app.services.matchers.subscheine_bool import CERT_TYPES_NO_EXPIRY, DOC_TYPE_CODES_NO_EXPIRY
from app.services.matchers.types import Decision

from app.services.matchers.commit_types import CommitResult, CommitTarget


def _coerce_date(value: Any) -> date | None:
    text_value = str(value or "").strip()
    if not text_value:
        return None
    try:
        return date.fromisoformat(text_value)
    except ValueError:
        return None


def _resolve_document_type_id(db: Session, code: str) -> UUID | None:
    row = db.execute(
        select(DocumentType.id).where(DocumentType.code == code).order_by(DocumentType.created_at.desc()).limit(1)
    ).scalar_one_or_none()
    return row


def _cert_type_skips_expiry(doc_type_code: str, decision: Decision | None) -> bool:
    code = normalize_doc_type_code(doc_type_code)
    if code in DOC_TYPE_CODES_NO_EXPIRY:
        return True
    if decision and str(decision.accepted_fields.get("cert_type") or "") in CERT_TYPES_NO_EXPIRY:
        return True
    return False


def commit_subscheine_document(
    db: Session,
    *,
    doc_type_code: str,
    decision: Decision | None,
    target: CommitTarget,
    user_fields: dict[str, Any] | None = None,
) -> CommitResult:
    """Persist a subschein/certificate document row."""
    code = normalize_doc_type_code(doc_type_code)
    if not is_subscheine_code(code):
        return CommitResult(status="unsupported", message=f"not_subscheine:{code}", skipped=True)

    doc_type_id = _resolve_document_type_id(db, code)
    if not doc_type_id:
        return CommitResult(status="missing_doc_type", message=f"unknown_doc_type:{code}", skipped=True)

    fields = {**dict((decision.accepted_fields if decision else {}) or {}), **dict(user_fields or {})}
    issue_date = _coerce_date(fields.get("issue_date"))
    valid_from = _coerce_date(fields.get("valid_from"))
    skip_expiry = _cert_type_skips_expiry(code, decision)
    valid_until = None if skip_expiry else _coerce_date(fields.get("valid_until") or fields.get("expiry_date"))
    reference_no = str(fields.get("document_number") or fields.get("schein_number") or fields.get("reference_no") or "").strip() or None
    notes = str(fields.get("notes") or target.notes or "").strip() or None

    if not target.file_path or not Path(target.file_path).exists():
        return CommitResult(status="missing_file", message="file_path_missing", skipped=True)

    existing_doc = None
    if target.content_hash:
        existing_doc = db.execute(
            select(Document)
            .where(Document.content_hash == target.content_hash, Document.deleted_at.is_(None))
            .order_by(Document.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()

    owner_kind = target.owner_kind or OwnerKind.contractor.value
    if existing_doc is None:
        existing_doc = Document(
            document_type_id=doc_type_id,
            file_path=str(target.file_path),
            original_filename=target.original_filename,
            mime_type=target.mime_type or "application/octet-stream",
            size_bytes=target.size_bytes,
            source=target.source,
            owner_kind=owner_kind,
            owner_id=target.owner_id,
            issue_date=issue_date,
            valid_from=valid_from,
            valid_until=valid_until,
            reference_no=reference_no,
            content_hash=target.content_hash,
            ocr_text=target.ocr_text,
            review_status=ReviewStatus.classified.value,
            status=DocumentStatus.assigned.value,
            notes=notes,
        )
        db.add(existing_doc)
        db.flush()
    else:
        existing_doc.document_type_id = doc_type_id
        existing_doc.owner_kind = owner_kind
        existing_doc.owner_id = target.owner_id
        if target.file_path and Path(target.file_path).exists():
            existing_doc.file_path = str(target.file_path)
        if target.original_filename:
            existing_doc.original_filename = target.original_filename
        if issue_date and existing_doc.issue_date is None:
            existing_doc.issue_date = issue_date
        if valid_from and existing_doc.valid_from is None:
            existing_doc.valid_from = valid_from
        if valid_until is not None and existing_doc.valid_until is None:
            existing_doc.valid_until = valid_until
        if reference_no and not existing_doc.reference_no:
            existing_doc.reference_no = reference_no
        if notes:
            existing_doc.notes = notes

    return CommitResult(
        status="committed",
        document_id=existing_doc.id,
        details={"doc_type_code": code, "skip_expiry": skip_expiry},
    )


__all__ = ["commit_subscheine_document"]
