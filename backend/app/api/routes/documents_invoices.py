"""Dedicated invoice-domain routes (canonical API for Rechnungsliste)."""
from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_current_user_from_bearer_or_query
from app.core.config import get_settings
from app.core.db import get_db
from app.models.document import Document
from app.models.document_invoice import DocumentInvoice
from app.models.document_invoice_wrong import DocumentInvoiceWrong
from app.models.mandant import Mandant
from app.models.user import User
from app.services import document_invoices
from app.services import document_invoices_wrong
from app.services import invoice_commit_resolution
from app.services import document_file_resolver as file_resolver
from app.services.buchhaltungsbutler import BuchhaltungsButlerError
from app.services.invoice_file_storage import apply_path_fields_from_file


settings = get_settings()
router = APIRouter(prefix="/documents-invoices", tags=["documents-invoices"])


def _sharepoint_url_from_notes(notes_raw: str | None) -> str | None:
    try:
        notes = json.loads(notes_raw or "{}")
    except json.JSONDecodeError:
        return None
    url = notes.get("sharepoint_web_url")
    return str(url).strip() if url else None


def _invoice_sharepoint_meta_from_notes(notes_raw: str | None) -> dict[str, Any]:
    try:
        notes = json.loads(notes_raw or "{}")
    except json.JSONDecodeError:
        return {}
    if not isinstance(notes, dict):
        return {}
    return {
        "sharepoint_copy_status": notes.get("sharepoint_copy_status"),
        "sharepoint_copy_attempts": notes.get("sharepoint_copy_attempts"),
        "sharepoint_copy_last_error": notes.get("sharepoint_copy_last_error"),
        "sharepoint_item_id": notes.get("sharepoint_item_id"),
        "sharepoint_web_url": notes.get("sharepoint_web_url"),
    }


def _serialize_document_invoice(
    db: Session,
    row: DocumentInvoice,
    *,
    document_row: Document | None = None,
) -> dict[str, Any]:
    resolved = file_resolver.resolve_invoice_file(db, row, document=document_row)
    file_status = file_resolver.classify_invoice_file_status(row, resolved)
    doc_name = row.original_filename or (document_row.original_filename if document_row else None)
    stored_name = row.new_filename or (document_row.new_filename if document_row else None)
    invoice_sp = _invoice_sharepoint_meta_from_notes(row.notes)
    sp_status = document_row.sharepoint_copy_status if document_row else invoice_sp.get("sharepoint_copy_status")
    sp_attempts = int(document_row.sharepoint_copy_attempts or 0) if document_row else int(invoice_sp.get("sharepoint_copy_attempts") or 0)
    sp_last_error = document_row.sharepoint_copy_last_error if document_row else invoice_sp.get("sharepoint_copy_last_error")
    sp_web_url = _sharepoint_url_from_notes(document_row.notes if document_row else row.notes)
    mandant_name = None
    if row.mandant_id:
        mandant_row = db.get(Mandant, row.mandant_id)
        if mandant_row is not None and mandant_row.deleted_at is None:
            mandant_name = mandant_row.company_name

    return {
        "id": str(row.id),
        "document_id": str(row.document_id) if row.document_id else None,
        "document_file_name": doc_name or resolved.display_filename,
        "document_stored_name": stored_name or resolved.display_filename,
        "document_file_path": row.file_path,
        "resolved_file_path": str(resolved.path) if resolved.path else None,
        "file_exists": resolved.exists,
        "file_status": file_status,
        "display_filename": resolved.display_filename,
        "storage_data_table": row.storage_data_table,
        "content_hash": row.content_hash,
        "invoice_file_source": resolved.source if resolved.exists or resolved.path else None,
        "document_sharepoint_copy_status": sp_status,
        "document_sharepoint_copy_attempts": sp_attempts,
        "document_sharepoint_copy_last_error": sp_last_error,
        "document_sharepoint_web_url": sp_web_url,
        "sender_type": row.sender_type,
        "sender_reference_id": row.sender_reference_id,
        "mandant_id": str(row.mandant_id) if row.mandant_id else None,
        "mandant_name": mandant_name,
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
        "value_net_euro": float(row.value_net_euro) if row.value_net_euro is not None else None,
        "value_vat_euro": float(row.value_vat_euro) if row.value_vat_euro is not None else None,
        "value_vat_percent": float(row.value_vat_percent) if row.value_vat_percent is not None else None,
        "value_gross_euro": float(row.value_gross_euro) if row.value_gross_euro is not None else None,
        "currency": row.currency or "EUR",
        "invoices_text_original": row.invoices_text_original,
        "invoice_text_german": row.invoice_text_german,
        "policy_contract": row.policy_contract,
        "policy_decision_version": row.policy_decision_version,
        "tax_exchange": bool(row.tax_exchange),
        "invoice_date": row.invoice_date.isoformat() if row.invoice_date else None,
        "invoice_nr": row.invoice_nr,
        "tax_id": row.tax_id,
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
        "source_email_id": str(row.source_email_id) if row.source_email_id else None,
        "mailbox": row.mailbox,
        "message_id_o365": row.message_id_o365,
        "notes": row.notes,
        "invoice_correct": bool(row.invoice_correct),
        "invoice_correct_reason": row.invoice_correct_reason,
        "invoice_correct_source": row.invoice_correct_source,
        "invoice_correct_updated_at": row.invoice_correct_updated_at.isoformat() if row.invoice_correct_updated_at else None,
    }


def _invoice_validation_http_error(exc: ValueError) -> HTTPException:
    detail = str(exc)
    if detail.startswith("invoice_validation_error::"):
        field_blob = detail.split("::", 1)[1]
        try:
            field_errors = json.loads(field_blob)
        except Exception:
            field_errors = {"_error": "invalid_validation_payload"}
        return HTTPException(status_code=400, detail={"code": "invoice_validation_error", "fields": field_errors})
    if detail in {
        "Unsupported sender_type",
        "sender_reference_id_missing",
        "sender_type_required_for_sender_reference_id",
        "sender_reference_id_must_be_uuid",
        "sender_reference_id_not_found_for_sender_type",
        "Unsupported classification_status",
    }:
        return HTTPException(status_code=400, detail=detail)
    return HTTPException(status_code=404, detail=detail)


def _docs_by_id(db: Session, rows: list[DocumentInvoice]) -> dict[UUID, Document]:
    doc_ids = [row.document_id for row in rows if row.document_id]
    if not doc_ids:
        return {}
    docs = db.execute(select(Document).where(Document.id.in_(doc_ids), Document.deleted_at.is_(None))).scalars().all()
    return {doc.id: doc for doc in docs}


@router.get("", summary="List invoice rows")
def list_invoice_rows_route(
    sender_type: str | None = None,
    sender_reference_id: str | None = None,
    sender_firstname: str | None = None,
    sender_lastname: str | None = None,
    mandant_id: str | None = None,
    invoice_month: str | None = None,
    invoice_type: str | None = None,
    paid_status: str | None = None,
    classification_status: str | None = None,
    bb_sync_status: str | None = None,
    is_booked: bool | None = None,
    invoice_correct: bool | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    parsed_mandant_id = None
    if mandant_id:
        try:
            parsed_mandant_id = UUID(str(mandant_id))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="mandant_id_must_be_uuid") from exc
    rows = document_invoices.list_invoice_rows(
        db,
        sender_type=sender_type,
        sender_reference_id=sender_reference_id,
        sender_firstname=sender_firstname,
        sender_lastname=sender_lastname,
        mandant_id=parsed_mandant_id,
        invoice_month=invoice_month,
        invoice_type=invoice_type,
        paid_status=paid_status,
        classification_status=classification_status,
        bb_sync_status=bb_sync_status,
        is_booked=is_booked,
        invoice_correct=invoice_correct,
        limit=limit,
    )
    docs_by_id = _docs_by_id(db, rows)
    return [_serialize_document_invoice(db, row, document_row=docs_by_id.get(row.document_id)) for row in rows]


def _serialize_wrong_invoice(db: Session, row: DocumentInvoiceWrong) -> dict[str, Any]:
    payload = _serialize_document_invoice(db, row)  # type: ignore[arg-type]
    payload["storage_data_table"] = "documents_invoices_wrong"
    return payload


@router.get("/wrong", summary="List wrong/superseded invoice rows")
def list_wrong_invoice_rows_route(
    sender_type: str | None = None,
    sender_reference_id: str | None = None,
    invoice_correct: bool | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = document_invoices_wrong.list_wrong_invoice_rows(
        db,
        sender_type=sender_type,
        sender_reference_id=sender_reference_id,
        invoice_correct=invoice_correct,
        limit=limit,
    )
    return [_serialize_wrong_invoice(db, row) for row in rows]


@router.patch("/{invoice_id}/invoice-correct", summary="Set invoice_correct flag")
def patch_invoice_correct_route(
    invoice_id: UUID,
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    row = document_invoices.get_invoice_by_id(db, invoice_id=invoice_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Invoice metadata not found")
    invoice_correct = bool(payload.get("invoice_correct", False))
    reason = str(payload.get("invoice_correct_reason") or ("manual" if not invoice_correct else "")).strip() or None
    source = str(payload.get("invoice_correct_source") or "manual").strip() or "manual"
    document_invoices_wrong.set_invoice_correctness(
        db,
        row=row,
        invoice_correct=invoice_correct,
        reason=reason,
        source=source,
    )
    db.commit()
    db.refresh(row)
    doc = db.get(Document, row.document_id) if row.document_id else None
    return _serialize_document_invoice(db, row, document_row=doc)


@router.post("/{invoice_id}/recompute-correctness", summary="Re-run invoice_correct checks")
def recompute_invoice_correctness_route(
    invoice_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    row = invoice_commit_resolution.recompute_invoice_correctness(db, invoice_id=invoice_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Invoice metadata not found")
    db.commit()
    db.refresh(row)
    doc = db.get(Document, row.document_id) if row.document_id else None
    return _serialize_document_invoice(db, row, document_row=doc)


@router.post("/{invoice_id}/move-to-wrong", summary="Move invoice row to wrong archive")
def move_invoice_to_wrong_route(
    invoice_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    row = document_invoices.get_invoice_by_id(db, invoice_id=invoice_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Invoice metadata not found")
    wrong = document_invoices_wrong.move_invoice_to_wrong(
        db,
        invoice_row=row,
        reason="manual",
        source="manual",
    )
    if wrong is None:
        raise HTTPException(status_code=409, detail="move_to_wrong_blocked_booked_or_bb")
    db.commit()
    return _serialize_wrong_invoice(db, wrong)


@router.get("/consistency", summary="Diagnose invoice DB/file consistency")
def invoice_consistency_report(
    sample_limit: int = Query(default=200, ge=10, le=1000),
    verify_hash: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    invoices_root = Path(settings.documents_storage_root).parent / "rechnungseingang"
    legacy_root = Path(settings.documents_storage_root).parent / "committed" / "documents"
    return document_invoices.invoice_storage_consistency(
        db,
        invoices_root=invoices_root,
        legacy_root=legacy_root,
        sample_limit=sample_limit,
        verify_hash=verify_hash,
    )


@router.get("/by-document/{document_id}", summary="Get invoice row by document id")
def get_invoice_by_document_route(
    document_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    row = document_invoices.get_invoice_by_document_id(db, document_id=document_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Invoice metadata not found")
    doc = db.get(Document, document_id)
    return _serialize_document_invoice(db, row, document_row=doc)


@router.put("/by-document/{document_id}", summary="Create/update invoice row by document id")
def upsert_invoice_by_document_route(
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
        raise _invoice_validation_http_error(exc) from exc
    doc = db.get(Document, document_id)
    return _serialize_document_invoice(db, row, document_row=doc)


@router.post("/by-document/{document_id}/push", summary="Push invoice row to Buchhaltungsbutler")
def push_invoice_by_document_route(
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
        detail = str(exc)
        if detail == "invoice_not_finalized":
            raise HTTPException(status_code=409, detail=detail) from exc
        raise HTTPException(status_code=404, detail=detail) from exc
    except BuchhaltungsButlerError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    doc = db.get(Document, document_id)
    return {
        "ok": True,
        "invoice": _serialize_document_invoice(db, row, document_row=doc),
        "remote_response": remote_response,
    }


@router.get("/{invoice_id}", summary="Get invoice row by invoice id")
def get_invoice_by_id_route(
    invoice_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    row = document_invoices.get_invoice_by_id(db, invoice_id=invoice_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Invoice metadata not found")
    doc = db.get(Document, row.document_id) if row.document_id else None
    return _serialize_document_invoice(db, row, document_row=doc)


@router.put("/{invoice_id}", summary="Update invoice metadata by invoice id")
def upsert_invoice_by_id_route(
    invoice_id: UUID,
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        row = document_invoices.upsert_invoice_by_id(
            db,
            invoice_id=invoice_id,
            payload=payload or {},
        )
    except ValueError as exc:
        raise _invoice_validation_http_error(exc) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="invoice_update_conflict") from exc
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail="invoice_update_failed") from exc
    doc = db.get(Document, row.document_id) if row.document_id else None
    return _serialize_document_invoice(db, row, document_row=doc)


@router.delete("/{invoice_id}", summary="Soft-delete invoice row")
def delete_invoice_by_id_route(
    invoice_id: UUID,
    mode: str = Query(default="db_only", pattern="^(db_only|full)$"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        row, meta = document_invoices.soft_delete_invoice_by_id(db, invoice_id=invoice_id, mode=mode)
    except ValueError as exc:
        detail = str(exc)
        status_code = 400 if detail == "Unsupported delete mode" else 404
        raise HTTPException(status_code=status_code, detail=detail) from exc
    return {
        "ok": True,
        "id": str(row.id),
        "deleted_at": row.deleted_at.isoformat() if row.deleted_at else None,
        **meta,
    }


@router.get("/{invoice_id}/file", summary="Get invoice file")
def get_invoice_file(
    invoice_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user_from_bearer_or_query),
) -> FileResponse:
    row = db.execute(
        select(DocumentInvoice).where(
            DocumentInvoice.id == invoice_id,
            DocumentInvoice.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Invoice metadata not found")
    doc = db.get(Document, row.document_id) if row.document_id else None
    resolved = file_resolver.resolve_invoice_file(db, row, document=doc)
    if resolved.exists and resolved.path and not str(row.file_path or "").strip():
        apply_path_fields_from_file(row, resolved.path, document=doc)
        db.commit()
    return file_resolver.build_file_response(resolved, not_found_detail="Invoice file missing on server")
