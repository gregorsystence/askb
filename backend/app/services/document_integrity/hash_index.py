"""Materialized hash index from committed DB rows."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document import Document
from app.models.document_invoice import DocumentInvoice
from app.models.document_invoice_wrong import DocumentInvoiceWrong
from app.services.document_integrity.types import IntegrityMatch


def _row_to_match(row: Any, *, storage_table: str) -> IntegrityMatch:
    return IntegrityMatch(
        storage_table=storage_table,
        row_id=str(row.id),
        content_hash=str(getattr(row, "content_hash", None) or "").strip() or None,
        invoice_nr=getattr(row, "invoice_nr", None),
        invoice_date=(
            row.invoice_date.isoformat()
            if getattr(row, "invoice_date", None) is not None
            else None
        ),
        sender_type=getattr(row, "sender_type", None),
        sender_reference_id=getattr(row, "sender_reference_id", None),
        file_path=getattr(row, "file_path", None),
    )


def load_hash_index(db: Session) -> dict[str, list[IntegrityMatch]]:
    by_hash: dict[str, list[IntegrityMatch]] = {}

    def _add(match: IntegrityMatch) -> None:
        key = str(match.content_hash or "").strip()
        if not key:
            return
        by_hash.setdefault(key, []).append(match)

    for row in db.execute(
        select(DocumentInvoice).where(
            DocumentInvoice.deleted_at.is_(None),
            DocumentInvoice.content_hash.is_not(None),
        )
    ).scalars():
        _add(_row_to_match(row, storage_table="documents_invoices"))

    for row in db.execute(
        select(DocumentInvoiceWrong).where(
            DocumentInvoiceWrong.deleted_at.is_(None),
            DocumentInvoiceWrong.content_hash.is_not(None),
        )
    ).scalars():
        _add(_row_to_match(row, storage_table="documents_invoices_wrong"))

    for row in db.execute(
        select(Document).where(
            Document.deleted_at.is_(None),
            Document.content_hash.is_not(None),
        )
    ).scalars():
        _add(
            IntegrityMatch(
                storage_table="documents",
                row_id=str(row.id),
                content_hash=str(row.content_hash or "").strip() or None,
                file_path=row.file_path,
            )
        )

    return by_hash


def lookup_by_hash(db: Session, content_hash: str) -> list[IntegrityMatch]:
    token = str(content_hash or "").strip()
    if not token:
        return []
    return list(load_hash_index(db).get(token, []))


def lookup_invoice_by_id(db: Session, invoice_id: UUID) -> IntegrityMatch | None:
    row = db.get(DocumentInvoice, invoice_id)
    if row is None or row.deleted_at is not None:
        wrong = db.get(DocumentInvoiceWrong, invoice_id)
        if wrong is None or wrong.deleted_at is not None:
            return None
        return _row_to_match(wrong, storage_table="documents_invoices_wrong")
    return _row_to_match(row, storage_table="documents_invoices")
