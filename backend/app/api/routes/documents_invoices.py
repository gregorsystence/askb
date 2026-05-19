"""Dedicated invoice-domain routes (additive to /documents endpoints)."""
from __future__ import annotations

import json
from uuid import UUID
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.user import User
from app.services import document_invoices
from app.services.buchhaltungsbutler import BuchhaltungsButlerError


router = APIRouter(prefix="/documents-invoices", tags=["documents-invoices"])


def _serialize_invoice(row) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "document_id": str(row.document_id) if row.document_id else None,
        "storage_data_table": row.storage_data_table,
        "file_path": row.file_path,
        "original_filename": row.original_filename,
        "new_filename": row.new_filename,
        "mime_type": row.mime_type,
        "size_bytes": row.size_bytes,
        "content_hash": row.content_hash,
        "sender_type": row.sender_type,
        "sender_reference_id": row.sender_reference_id,
        "mandant_id": str(row.mandant_id) if row.mandant_id else None,
        "mandant_contact_id": str(row.mandant_contact_id) if row.mandant_contact_id else None,
        "invoice_type": row.invoice_type,
        "paid_status": row.paid_status,
        "classification_status": row.classification_status,
        "classification_status_comment": row.classification_status_comment,
        "classification_status_updated_at": row.classification_status_updated_at.isoformat() if row.classification_status_updated_at else None,
        "is_booked": bool(row.is_booked),
        "booked_at": row.booked_at.isoformat() if row.booked_at else None,
        "bb_sync_status": row.bb_sync_status,
        "bb_last_push_at": row.bb_last_push_at.isoformat() if row.bb_last_push_at else None,
        "bb_last_error": row.bb_last_error,
        "bb_external_id": row.bb_external_id,
        "value_euro": float(row.value_euro) if row.value_euro is not None else None,
        "value_net_euro": float(row.value_net_euro) if row.value_net_euro is not None else None,
        "value_vat_euro": float(row.value_vat_euro) if row.value_vat_euro is not None else None,
        "value_vat_percent": float(row.value_vat_percent) if row.value_vat_percent is not None else None,
        "value_gross_euro": float(row.value_gross_euro) if row.value_gross_euro is not None else None,
        "invoices_text_original": row.invoices_text_original,
        "invoice_text_german": row.invoice_text_german,
        "policy_contract": row.policy_contract,
        "policy_decision_version": row.policy_decision_version,
        "tax_exchange": bool(row.tax_exchange),
        "invoice_date": row.invoice_date.isoformat() if row.invoice_date else None,
        "invoice_nr": row.invoice_nr,
        "sender_name": row.sender_name,
        "sender_firstname": row.sender_firstname,
        "sender_company": row.sender_company,
        "sender_street": row.sender_street,
        "sender_email": row.sender_email,
        "sender_hausnr": row.sender_hausnr,
        "sender_plz": row.sender_plz,
        "sender_city": row.sender_city,
        "sender_country": row.sender_country,
        "recipient_name": row.recipient_name,
        "recipient_firstname": row.recipient_firstname,
        "recipient_company": row.recipient_company,
        "recipient_street": row.recipient_street,
        "recipient_hausnr": row.recipient_hausnr,
        "recipient_city": row.recipient_city,
        "recipient_plz": row.recipient_plz,
        "recipient_country": row.recipient_country,
        "source_stage_item_id": str(row.source_stage_item_id) if row.source_stage_item_id else None,
        "notes": row.notes,
    }


@router.get("", summary="List invoice rows (dedicated router)")
def list_invoice_rows(
    sender_type: str | None = None,
    sender_reference_id: str | None = None,
    invoice_type: str | None = None,
    paid_status: str | None = None,
    classification_status: str | None = None,
    bb_sync_status: str | None = None,
    is_booked: bool | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = document_invoices.list_invoice_rows(
        db,
        sender_type=sender_type,
        sender_reference_id=sender_reference_id,
        invoice_type=invoice_type,
        paid_status=paid_status,
        classification_status=classification_status,
        bb_sync_status=bb_sync_status,
        is_booked=is_booked,
        limit=limit,
    )
    return [_serialize_invoice(row) for row in rows]


@router.get("/{document_id}", summary="Get invoice row by document id")
def get_invoice_row(
    document_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    row = document_invoices.get_invoice_by_document_id(db, document_id=document_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Invoice metadata not found")
    return _serialize_invoice(row)


@router.put("/{document_id}", summary="Create/update invoice row by document id")
def upsert_invoice_row(
    document_id: UUID,
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        row = document_invoices.upsert_invoice_by_document_id(
            db,
            document_id=document_id,
            payload=payload or {},
        )
    except ValueError as exc:
        detail = str(exc)
        if detail.startswith("invoice_validation_error::"):
            field_blob = detail.split("::", 1)[1]
            try:
                field_errors = json.loads(field_blob)
            except Exception:
                field_errors = {"_error": "invalid_validation_payload"}
            raise HTTPException(status_code=400, detail={"code": "invoice_validation_error", "fields": field_errors}) from exc
        raise HTTPException(status_code=400, detail=detail) from exc
    return _serialize_invoice(row)


@router.post("/{document_id}/push", summary="Push invoice row to Buchhaltungsbutler")
def push_invoice_row(
    document_id: UUID,
    payload: dict[str, Any] | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    data = payload or {}
    path = str(data.get("path") or "invoices/import").strip()
    dry_run = bool(data.get("dry_run", False))
    try:
        row, remote_response = document_invoices.push_invoice_to_buchhaltungsbutler(
            db,
            document_id=document_id,
            path=path,
            dry_run=dry_run,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except BuchhaltungsButlerError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {
        "ok": True,
        "invoice": _serialize_invoice(row),
        "remote_response": remote_response,
    }

