"""Live integrity evaluation for a single file or hash."""
from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_invoice import DocumentInvoice
from app.services import document_invoices
from app.services.document_integrity.content_matcher import (
    build_invoice_business_key,
    build_version_group_key,
    invoice_row_business_key,
)
from app.services.document_integrity.file_presence import resolve_match_file_presence
from app.services.document_integrity.hash_index import lookup_by_hash
from app.services.document_integrity.types import IntegrityClass, IntegrityMatch, IntegrityResult
from app.services.document_integrity.version_detector import is_correction_candidate


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _find_content_matches(
    db: Session,
    *,
    sender_type: str | None,
    sender_reference_id: str | None,
    invoice_nr: str | None,
    invoice_date: Any,
    exclude_hash: str | None,
) -> list[IntegrityMatch]:
    nr_norm = document_invoices._normalize_invoice_nr(invoice_nr)
    date_val = document_invoices._safe_date(invoice_date)
    if not nr_norm or date_val is None:
        return []
    stmt = select(DocumentInvoice).where(
        DocumentInvoice.deleted_at.is_(None),
        DocumentInvoice.invoice_date == date_val,
    )
    ref = str(sender_reference_id or "").strip()
    if ref:
        stmt = stmt.where(DocumentInvoice.sender_reference_id == ref)
    sender = str(sender_type or "").strip()
    if sender:
        stmt = stmt.where(DocumentInvoice.sender_type == sender)
    matches: list[IntegrityMatch] = []
    for row in db.execute(stmt).scalars().all():
        if document_invoices._normalize_invoice_nr(row.invoice_nr) != nr_norm:
            continue
        row_hash = str(row.content_hash or "").strip()
        if exclude_hash and row_hash == exclude_hash:
            continue
        matches.append(
            IntegrityMatch(
                storage_table="documents_invoices",
                row_id=str(row.id),
                content_hash=row_hash or None,
                invoice_nr=row.invoice_nr,
                invoice_date=row.invoice_date.isoformat() if row.invoice_date else None,
                sender_type=row.sender_type,
                sender_reference_id=row.sender_reference_id,
                file_path=row.file_path,
            )
        )
    return matches


def evaluate_file_integrity(
    db: Session,
    *,
    content_hash: str,
    file_bytes: bytes | None = None,
    sender_type: str | None = None,
    sender_reference_id: str | None = None,
    invoice_nr: str | None = None,
    invoice_date: Any = None,
    subject: str | None = None,
    filename: str | None = None,
    text: str | None = None,
) -> IntegrityResult:
    token = str(content_hash or "").strip()
    if not token and file_bytes:
        token = sha256_bytes(file_bytes)
    if not token:
        return IntegrityResult(integrity_class=IntegrityClass.unique, content_hash="")

    hash_matches = lookup_by_hash(db, token)
    if hash_matches:
        presence = resolve_match_file_presence(db, hash_matches[0])
        return IntegrityResult(
            integrity_class=IntegrityClass.exact_duplicate,
            content_hash=token,
            hash_matches=hash_matches,
            file_presence=presence,
            reasons=["hash_match_committed"],
        )

    content_matches = _find_content_matches(
        db,
        sender_type=sender_type,
        sender_reference_id=sender_reference_id,
        invoice_nr=invoice_nr,
        invoice_date=invoice_date,
        exclude_hash=token,
    )
    if not content_matches:
        return IntegrityResult(integrity_class=IntegrityClass.unique, content_hash=token)

    peers = [m.as_dict() for m in content_matches]
    candidate = {
        "invoice_nr": invoice_nr,
        "invoice_date": invoice_date,
        "content_hash": token,
    }
    is_corr, reasons = is_correction_candidate(
        subject=subject,
        filename=filename,
        text=text,
        candidate=candidate,
        peers=peers,
    )
    biz_key = build_invoice_business_key(
        sender_type=sender_type,
        sender_reference_id=sender_reference_id,
        invoice_nr=invoice_nr,
        invoice_date=invoice_date,
    )
    version_group_id = build_version_group_key(biz_key)
    integrity_class = IntegrityClass.version_lineage if is_corr else IntegrityClass.content_match
    return IntegrityResult(
        integrity_class=integrity_class,
        content_hash=token,
        content_matches=content_matches,
        version_group_id=version_group_id,
        is_correction=is_corr,
        reasons=reasons or ["business_key_match"],
    )


def classify_commit_integrity(
    db: Session,
    *,
    content_hash: str,
    sender_type: str | None,
    sender_reference_id: str | None,
    invoice_nr: str | None,
    invoice_date: Any,
    subject: str | None = None,
    filename: str | None = None,
    text: str | None = None,
    is_correction_flag: bool | None = None,
) -> IntegrityClass:
    result = evaluate_file_integrity(
        db,
        content_hash=content_hash,
        sender_type=sender_type,
        sender_reference_id=sender_reference_id,
        invoice_nr=invoice_nr,
        invoice_date=invoice_date,
        subject=subject,
        filename=filename,
        text=text,
    )
    if is_correction_flag and result.integrity_class == IntegrityClass.content_match:
        return IntegrityClass.version_lineage
    return result.integrity_class


def invoice_business_key_from_row(row: DocumentInvoice) -> str | None:
    return invoice_row_business_key(row)
