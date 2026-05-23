"""Dedicated invoice-attachment routes (Rechnungsanhang list)."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.user import User
from app.services import document_invoices_attachments


router = APIRouter(prefix="/documents-invoices-attachments", tags=["documents-invoices-attachments"])


@router.get("")
def list_documents_invoices_attachments(
    invoice_nr: str | None = Query(default=None),
    bestellnummer: str | None = Query(default=None),
    projektnummer: str | None = Query(default=None),
    invoice_id: UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    rows = document_invoices_attachments.list_invoice_attachments(
        db,
        invoice_nr=invoice_nr,
        bestellnummer=bestellnummer,
        projektnummer=projektnummer,
        invoice_id=invoice_id,
        limit=limit,
        offset=offset,
    )
    return {
        "items": [document_invoices_attachments.serialize_invoice_attachment(row) for row in rows],
        "count": len(rows),
        "limit": limit,
        "offset": offset,
    }


@router.get("/{attachment_id}")
def get_documents_invoice_attachment(
    attachment_id: UUID,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    from app.models.document_invoice_attachment import DocumentInvoiceAttachment

    row = db.get(DocumentInvoiceAttachment, attachment_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="invoice_attachment_not_found")
    return document_invoices_attachments.serialize_invoice_attachment(row)
