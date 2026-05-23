"""Service helpers for invoice attachment (Rechnungsanhang) rows."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_invoice import DocumentInvoice
from app.models.document_invoice_attachment import DocumentInvoiceAttachment


def _safe_decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value).replace(",", "."))
    except (InvalidOperation, ValueError, TypeError):
        return None


def link_attachment_to_invoice_by_nr(db: Session, *, row: DocumentInvoiceAttachment, invoice_nr: str | None) -> None:
    nr = str(invoice_nr or row.invoice_nr or "").strip()
    if not nr:
        return
    parent = db.execute(
        select(DocumentInvoice)
        .where(
            DocumentInvoice.deleted_at.is_(None),
            DocumentInvoice.invoice_nr == nr,
        )
        .order_by(DocumentInvoice.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if parent is not None:
        row.invoice_id = parent.id
        row.invoice_nr = nr


def upsert_by_storage_payload(
    db: Session,
    *,
    payload: dict[str, Any],
    source_stage_item_id: UUID | None = None,
    source_stage_attachment_id: UUID | None = None,
    source_email_id: UUID | None = None,
) -> DocumentInvoiceAttachment:
    content_hash = str(payload.get("content_hash") or "").strip()
    if not content_hash:
        raise ValueError("content_hash_required")
    row = db.execute(
        select(DocumentInvoiceAttachment)
        .where(DocumentInvoiceAttachment.content_hash == content_hash, DocumentInvoiceAttachment.deleted_at.is_(None))
        .order_by(DocumentInvoiceAttachment.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        row = DocumentInvoiceAttachment(content_hash=content_hash)
        db.add(row)
        db.flush()

    row.storage_data_table = str(payload.get("storage_data_table") or "documents_invoices_attachments")
    for key in (
        "file_path",
        "original_filename",
        "new_filename",
        "mime_type",
        "source_file_path",
        "source_original_filename",
        "source_mime_type",
        "invoice_nr",
        "bestellnummer",
        "projektnummer",
        "kostenart",
        "ocr_text",
        "invoice_text_german",
        "classification_status",
        "mailbox",
        "message_id_o365",
        "notes",
    ):
        if key in payload:
            setattr(row, key, payload.get(key))
    if payload.get("size_bytes") is not None:
        try:
            row.size_bytes = int(payload.get("size_bytes"))
        except (TypeError, ValueError):
            pass
    if payload.get("currency"):
        row.currency = str(payload.get("currency") or "EUR").upper()
    if "value_net_euro" in payload:
        row.value_net_euro = _safe_decimal(payload.get("value_net_euro"))
    if "line_items" in payload:
        row.line_items = payload.get("line_items")
    if source_stage_item_id is not None:
        row.source_stage_item_id = source_stage_item_id
    if source_stage_attachment_id is not None:
        row.source_stage_attachment_id = source_stage_attachment_id
    if source_email_id is not None:
        row.source_email_id = source_email_id
    if payload.get("invoice_id"):
        try:
            row.invoice_id = UUID(str(payload.get("invoice_id")))
        except (ValueError, TypeError):
            pass

    link_attachment_to_invoice_by_nr(db, row=row, invoice_nr=str(payload.get("invoice_nr") or row.invoice_nr or ""))
    db.flush()
    return row


def list_invoice_attachments(
    db: Session,
    *,
    invoice_nr: str | None = None,
    bestellnummer: str | None = None,
    projektnummer: str | None = None,
    invoice_id: UUID | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[DocumentInvoiceAttachment]:
    stmt = select(DocumentInvoiceAttachment).where(DocumentInvoiceAttachment.deleted_at.is_(None))
    if invoice_id is not None:
        stmt = stmt.where(DocumentInvoiceAttachment.invoice_id == invoice_id)
    if invoice_nr:
        stmt = stmt.where(DocumentInvoiceAttachment.invoice_nr == invoice_nr.strip())
    if bestellnummer:
        stmt = stmt.where(DocumentInvoiceAttachment.bestellnummer == bestellnummer.strip())
    if projektnummer:
        stmt = stmt.where(DocumentInvoiceAttachment.projektnummer == projektnummer.strip())
    stmt = stmt.order_by(DocumentInvoiceAttachment.created_at.desc()).offset(max(offset, 0)).limit(min(max(limit, 1), 500))
    return list(db.execute(stmt).scalars().all())


def serialize_invoice_attachment(row: DocumentInvoiceAttachment) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "invoice_id": str(row.invoice_id) if row.invoice_id else None,
        "document_id": str(row.document_id) if row.document_id else None,
        "storage_data_table": row.storage_data_table,
        "file_path": row.file_path,
        "original_filename": row.original_filename,
        "new_filename": row.new_filename,
        "mime_type": row.mime_type,
        "size_bytes": row.size_bytes,
        "content_hash": row.content_hash,
        "invoice_nr": row.invoice_nr,
        "bestellnummer": row.bestellnummer,
        "projektnummer": row.projektnummer,
        "kostenart": row.kostenart,
        "value_net_euro": float(row.value_net_euro) if row.value_net_euro is not None else None,
        "currency": row.currency or "EUR",
        "line_items": row.line_items or [],
        "classification_status": row.classification_status,
        "source_stage_attachment_id": str(row.source_stage_attachment_id) if row.source_stage_attachment_id else None,
        "source_stage_item_id": str(row.source_stage_item_id) if row.source_stage_item_id else None,
        "source_email_id": str(row.source_email_id) if row.source_email_id else None,
        "mailbox": row.mailbox,
        "message_id_o365": row.message_id_o365,
        "notes": row.notes,
        "created_at": row.created_at.isoformat() if isinstance(row.created_at, datetime) else None,
        "updated_at": row.updated_at.isoformat() if isinstance(row.updated_at, datetime) else None,
    }
