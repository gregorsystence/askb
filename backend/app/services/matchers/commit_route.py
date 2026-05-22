"""Symmetrical commit router for document-type persistence (Phase C start)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models._base import DocumentSource, DocumentStatus, OwnerKind, ReviewStatus
from app.models.document import Document, DocumentType
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services.doc_type_registry import is_subscheine_code, normalize_doc_type_code
from app.services.matchers.subscheine_bool import CERT_TYPES_NO_EXPIRY, DOC_TYPE_CODES_NO_EXPIRY
from app.services.matchers.types import Decision

CommitScope = Literal["stage", "committed", "sharepoint"]


@dataclass(slots=True)
class CommitTarget:
    scope: CommitScope
    owner_kind: str | None = None
    owner_id: UUID | None = None
    file_path: str | None = None
    original_filename: str | None = None
    mime_type: str | None = None
    size_bytes: int | None = None
    content_hash: str | None = None
    ocr_text: str | None = None
    source: str = DocumentSource.email.value
    notes: str | None = None
    stage_item: MailStageItem | None = None
    stage_attachment: MailStageAttachment | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class CommitResult:
    status: str
    document_id: UUID | None = None
    message: str | None = None
    skipped: bool = False
    details: dict[str, Any] = field(default_factory=dict)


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
        if issue_date:
            existing_doc.issue_date = issue_date
        if valid_from:
            existing_doc.valid_from = valid_from
        existing_doc.valid_until = valid_until
        if reference_no:
            existing_doc.reference_no = reference_no
        if notes:
            existing_doc.notes = notes

    return CommitResult(
        status="committed",
        document_id=existing_doc.id,
        details={"doc_type_code": code, "skip_expiry": skip_expiry},
    )


def commit_for_doctype(
    db: Session,
    *,
    doc_type_code: str,
    decision: Decision | None,
    target: CommitTarget,
    user_fields: dict[str, Any] | None = None,
) -> CommitResult:
    """Route commit persistence to the doc-type-specific handler."""
    code = normalize_doc_type_code(doc_type_code)
    if is_subscheine_code(code) or code in {"other_proof", "su_scheine"}:
        effective = code
        if decision and decision.accepted_fields.get("cert_type"):
            effective = normalize_doc_type_code(str(decision.accepted_fields["cert_type"]))
        if effective in {"other_proof", "su_scheine", "subschein"}:
            effective = code if code not in {"other_proof", "su_scheine", "subschein"} else "other_proof"
        return commit_subscheine_document(
            db,
            doc_type_code=effective,
            decision=decision,
            target=target,
            user_fields=user_fields,
        )
    return CommitResult(status="unsupported", message=f"commit_not_implemented:{code}", skipped=True)


__all__ = [
    "CommitResult",
    "CommitScope",
    "CommitTarget",
    "commit_for_doctype",
    "commit_subscheine_document",
]
