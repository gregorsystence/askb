"""Slim list routes for typed document storage tables."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_current_user_from_bearer_or_query
from app.core.db import get_db
from app.models.document_contract import DocumentContract
from app.models.document_customer import DocumentCustomer
from app.models.document_order import DocumentOrder
from app.models.document_timesheet import DocumentTimesheet
from app.models.user import User


def _notes_dict(row: Any) -> dict[str, Any]:
    raw = str(getattr(row, "notes", None) or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (json.JSONDecodeError, ValueError):
        return {}


def _serialize_row(row: Any) -> dict[str, Any]:
    notes = _notes_dict(row)
    fp = getattr(row, "file_path", None)
    data = {
        "id": str(row.id),
        "storage_data_table": row.storage_data_table,
        "file_path": fp,
        "file_exists": bool(fp and Path(str(fp)).exists()),
        "sharepoint_status": notes.get("sharepoint_copy_status") or "pending",
        "sharepoint_web_url": notes.get("sharepoint_web_url"),
        "original_filename": row.original_filename,
        "new_filename": getattr(row, "new_filename", None),
        "mime_type": getattr(row, "mime_type", None),
        "size_bytes": getattr(row, "size_bytes", None),
        "content_hash": getattr(row, "content_hash", None),
        "source_file_path": getattr(row, "source_file_path", None),
        "source_original_filename": getattr(row, "source_original_filename", None),
        "source_mime_type": getattr(row, "source_mime_type", None),
        "sender_type": getattr(row, "sender_type", None),
        "sender_reference_id": getattr(row, "sender_reference_id", None),
        "mandant_id": str(row.mandant_id) if getattr(row, "mandant_id", None) else None,
        "mailbox": getattr(row, "mailbox", None),
        "message_id_o365": getattr(row, "message_id_o365", None),
        "source_stage_item_id": str(row.source_stage_item_id) if getattr(row, "source_stage_item_id", None) else None,
        "source_email_id": str(row.source_email_id) if getattr(row, "source_email_id", None) else None,
        "notes": getattr(row, "notes", None),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }
    if hasattr(row, "period_start"):
        data["period_start"] = row.period_start.isoformat() if row.period_start else None
        data["period_end"] = row.period_end.isoformat() if row.period_end else None
        data["hours_total"] = float(row.hours_total) if row.hours_total is not None else None
        data["worker_name"] = row.worker_name
    if hasattr(row, "contract_number"):
        data["contract_number"] = row.contract_number
        data["contract_subtype"] = getattr(row, "contract_subtype", None)
        data["contract_part"] = getattr(row, "contract_part", None)
        data["contract_date"] = row.contract_date.isoformat() if row.contract_date else None
        data["contract_name"] = getattr(row, "contract_name", None)
        data["project_number"] = getattr(row, "project_number", None)
        data["signature_status"] = getattr(row, "signature_status", None)
    if hasattr(row, "order_number"):
        data["order_number"] = row.order_number
        data["order_date"] = row.order_date.isoformat() if getattr(row, "order_date", None) else None
        data["project_number"] = getattr(row, "project_number", None)
    if hasattr(row, "document_type_id"):
        data["document_type_id"] = str(row.document_type_id)
    if hasattr(row, "customer_id"):
        data["customer_id"] = str(row.customer_id) if row.customer_id else None
    if hasattr(row, "customer_contact_id"):
        data["customer_contact_id"] = str(row.customer_contact_id) if row.customer_contact_id else None
    if hasattr(row, "valid_from"):
        data["valid_from"] = row.valid_from.isoformat() if row.valid_from else None
        data["valid_until"] = row.valid_until.isoformat() if row.valid_until else None
        data["reference_no"] = row.reference_no
    return data


timesheets_router = APIRouter(prefix="/documents-timesheets", tags=["documents-timesheets"])
contracts_router = APIRouter(prefix="/documents-contracts", tags=["documents-contracts"])
orders_router = APIRouter(prefix="/documents-orders", tags=["documents-orders"])
customers_router = APIRouter(prefix="/documents-customer", tags=["documents-customer"])


@timesheets_router.get("", summary="List timesheet document rows")
def list_timesheet_rows(
    sender_type: str | None = None,
    sender_reference_id: str | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    stmt = select(DocumentTimesheet).where(DocumentTimesheet.deleted_at.is_(None))
    if sender_type:
        stmt = stmt.where(DocumentTimesheet.sender_type == sender_type)
    if sender_reference_id:
        stmt = stmt.where(DocumentTimesheet.sender_reference_id == sender_reference_id)
    rows = db.execute(stmt.order_by(DocumentTimesheet.created_at.desc()).offset(offset).limit(limit)).scalars().all()
    return [_serialize_row(r) for r in rows]


@contracts_router.get("", summary="List contract document rows")
def list_contract_rows(
    sender_type: str | None = None,
    sender_reference_id: str | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    stmt = select(DocumentContract).where(DocumentContract.deleted_at.is_(None))
    if sender_type:
        stmt = stmt.where(DocumentContract.sender_type == sender_type)
    if sender_reference_id:
        stmt = stmt.where(DocumentContract.sender_reference_id == sender_reference_id)
    rows = db.execute(stmt.order_by(DocumentContract.created_at.desc()).offset(offset).limit(limit)).scalars().all()
    return [_serialize_row(r) for r in rows]


@contracts_router.get("/{contract_id}/file", summary="Serve contract document file")
def get_contract_file(
    contract_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user_from_bearer_or_query),
) -> FileResponse:
    row = db.get(DocumentContract, contract_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Contract not found")
    if not row.file_path or not Path(row.file_path).exists():
        raise HTTPException(status_code=404, detail="Contract file missing on server")
    return FileResponse(
        row.file_path,
        media_type=row.mime_type or "application/pdf",
        filename=row.original_filename or row.new_filename or Path(row.file_path).name,
    )


@orders_router.get("", summary="List order document rows")
def list_order_rows(
    sender_type: str | None = None,
    sender_reference_id: str | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    stmt = select(DocumentOrder).where(DocumentOrder.deleted_at.is_(None))
    if sender_type:
        stmt = stmt.where(DocumentOrder.sender_type == sender_type)
    if sender_reference_id:
        stmt = stmt.where(DocumentOrder.sender_reference_id == sender_reference_id)
    rows = db.execute(stmt.order_by(DocumentOrder.created_at.desc()).offset(offset).limit(limit)).scalars().all()
    return [_serialize_row(r) for r in rows]


@orders_router.get("/{order_id}/file", summary="Serve order document file")
def get_order_file(
    order_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user_from_bearer_or_query),
) -> FileResponse:
    row = db.get(DocumentOrder, order_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Order not found")
    if not row.file_path or not Path(row.file_path).exists():
        raise HTTPException(status_code=404, detail="Order file missing on server")
    return FileResponse(
        row.file_path,
        media_type=row.mime_type or "application/pdf",
        filename=row.original_filename or row.new_filename or Path(row.file_path).name,
    )


@customers_router.get("", summary="List customer document proof rows")
def list_customer_document_rows(
    customer_id: str | None = None,
    mandant_id: str | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    stmt = select(DocumentCustomer).where(DocumentCustomer.deleted_at.is_(None))
    if customer_id:
        stmt = stmt.where(DocumentCustomer.customer_id == UUID(customer_id))
    if mandant_id:
        stmt = stmt.where(DocumentCustomer.mandant_id == UUID(mandant_id))
    rows = db.execute(stmt.order_by(DocumentCustomer.created_at.desc()).offset(offset).limit(limit)).scalars().all()
    return [_serialize_row(r) for r in rows]
