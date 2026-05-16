"""Service helpers for invoice domain metadata linked to documents."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document import Document
from app.models.document import DocumentType
from app.models.document_invoice import DocumentInvoice


INVOICE_DOCUMENT_CODES = {
    "subcontractor_invoice",
    "supplier_invoice",
}


def _safe_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None


def _safe_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except Exception:
        return None


def _set_if_present(obj: DocumentInvoice, payload: dict[str, Any], field: str) -> None:
    if field in payload:
        setattr(obj, field, payload.get(field))


def list_invoice_rows(
    db: Session,
    *,
    sender_type: str | None = None,
    invoice_type: str | None = None,
    paid_status: str | None = None,
    limit: int = 200,
) -> list[DocumentInvoice]:
    stmt = select(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None)).order_by(DocumentInvoice.created_at.desc())
    if sender_type:
        stmt = stmt.where(DocumentInvoice.sender_type == sender_type)
    if invoice_type:
        stmt = stmt.where(DocumentInvoice.invoice_type == invoice_type)
    if paid_status:
        stmt = stmt.where(DocumentInvoice.paid_status == paid_status)
    stmt = stmt.limit(max(1, min(limit, 1000)))
    return db.execute(stmt).scalars().all()


def get_invoice_by_document_id(db: Session, *, document_id: UUID) -> DocumentInvoice | None:
    return db.execute(
        select(DocumentInvoice).where(
            DocumentInvoice.document_id == document_id,
            DocumentInvoice.deleted_at.is_(None),
        )
    ).scalar_one_or_none()


def upsert_invoice_by_document_id(
    db: Session,
    *,
    document_id: UUID,
    payload: dict[str, Any],
    source_stage_item_id: UUID | None = None,
) -> DocumentInvoice:
    doc = db.get(Document, document_id)
    if not doc or doc.deleted_at is not None:
        raise ValueError("Document not found")
    doc_type = db.execute(
        select(DocumentType).where(DocumentType.id == doc.document_type_id)
    ).scalar_one_or_none()
    if doc_type is None or doc_type.code not in INVOICE_DOCUMENT_CODES:
        raise ValueError("Document is not an invoice document type")
    row = get_invoice_by_document_id(db, document_id=document_id)
    if row is None:
        row = DocumentInvoice(document_id=document_id)
        db.add(row)
        db.flush()

    for field in (
        "sender_type",
        "invoice_type",
        "paid_status",
        "invoice_nr",
        "sender_name",
        "sender_firstname",
        "sender_company",
        "sender_street",
        "sender_email",
        "sender_hausnr",
        "sender_plz",
        "sender_city",
        "sender_country",
        "recipient_name",
        "recipient_firstname",
        "recipient_company",
        "recipient_street",
        "recipient_hausnr",
        "recipient_city",
        "recipient_plz",
        "recipient_country",
    ):
        _set_if_present(row, payload, field)

    if "value_euro" in payload:
        row.value_euro = _safe_decimal(payload.get("value_euro"))
    if "invoice_date" in payload:
        row.invoice_date = _safe_date(payload.get("invoice_date"))
    if source_stage_item_id is not None:
        row.source_stage_item_id = source_stage_item_id
    if payload.get("notes") is not None:
        row.notes = str(payload["notes"])

    db.commit()
    db.refresh(row)
    return row


def seed_invoice_row_if_document_is_invoice(
    db: Session,
    *,
    document_id: UUID,
    default_payload: dict[str, Any] | None = None,
    source_stage_item_id: UUID | None = None,
) -> DocumentInvoice | None:
    doc = db.get(Document, document_id)
    if not doc or doc.deleted_at is not None:
        return None
    doc_type = db.execute(
        select(DocumentType).where(DocumentType.id == doc.document_type_id)
    ).scalar_one_or_none()
    if doc_type is None or doc_type.code not in INVOICE_DOCUMENT_CODES:
        return None
    existing = get_invoice_by_document_id(db, document_id=document_id)
    if existing:
        return existing
    row = DocumentInvoice(document_id=document_id, source_stage_item_id=source_stage_item_id)
    defaults = default_payload or {}
    row.sender_type = defaults.get("sender_type")
    row.invoice_type = defaults.get("invoice_type")
    row.paid_status = defaults.get("paid_status")
    row.invoice_nr = defaults.get("invoice_nr")
    row.value_euro = _safe_decimal(defaults.get("value_euro"))
    row.invoice_date = _safe_date(defaults.get("invoice_date"))
    db.add(row)
    db.commit()
    db.refresh(row)
    return row
