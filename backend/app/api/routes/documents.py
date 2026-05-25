"""Document and import wizard routes."""
from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_current_user_from_bearer_or_query
from app.core.config import get_settings
from app.core.db import get_db
from app.models.document import Document, DocumentType
from app.models.document_invoice import DocumentInvoice
from app.models.import_batch import ImportBatch
from app.models.import_batch import ImportItem
from app.models.user import User
from app.services import document_import
from app.services import document_invoices
from app.services import document_file_resolver as file_resolver
from app.services.matchers.commit_route import CommitTarget, commit_for_doctype
from app.services.matchers.route import evaluate_for_doctype
from app.services.matchers.types import InputContext
from app.services.invoice_file_storage import apply_path_fields_from_file
from app.services import email_stage
from app.services.buchhaltungsbutler import BuchhaltungsButlerError
from app.services.document_rename_sync import apply_sync, preview_candidates
from app.services.document_scheine_paths import audit_scheine_paths, classify_document_file_status
from app.services.doc_type_registry import LEGACY_STORAGE_DOCUMENTS, STORAGE_SUSCHEINE, normalize_storage_table
from app.services import documents_overview


settings = get_settings()
router = APIRouter(prefix="/documents", tags=["documents"])


def _serialize_batch(batch: ImportBatch) -> dict[str, Any]:
    return {
        "id": str(batch.id),
        "kind": batch.kind,
        "source_label": batch.source_label,
        "status": batch.status,
        "started_at": batch.started_at.isoformat() if batch.started_at else None,
        "finished_at": batch.finished_at.isoformat() if batch.finished_at else None,
    }


def _derive_next_actions(batch: ImportBatch, state: dict[str, Any]) -> list[str]:
    if batch.status == "rejected":
        return ["resume_job"]
    step = state.get("current_step") or "scan"
    if step == "done":
        return []
    if step == "scan":
        return ["run_contractor", "pause_job"]
    if step == "extract":
        return ["pause_job"]
    if step in {"review", "commit"}:
        unresolved = int(state.get("review_unresolved_count") or 0)
        if unresolved > 0:
            return ["validate_candidate", "commit_contractor", "pause_job"]
        return ["commit_contractor", "pause_job"]
    return ["pause_job"]


def _derive_next_action_label(actions: list[str]) -> str:
    if not actions:
        return "Abgeschlossen"
    labels = {
        "run_contractor": "Contractor starten (Scan + Extract)",
        "validate_candidate": "Review offen (oder direkt committen)",
        "commit_contractor": "Contractor committen",
        "pause_job": "Job pausieren",
        "resume_job": "Job fortsetzen",
    }
    return labels.get(actions[0], actions[0])


def _enrich_state_for_ui(state: dict[str, Any], batch: ImportBatch) -> dict[str, Any]:
    out = dict(state or {})
    queue_raw = list(out.get("queue") or [])
    contractors_raw = list(out.get("contractors") or [])
    # Backward compatibility: support both state keys, but keep "queue" canonical.
    queue = queue_raw or contractors_raw
    idx = int(out.get("current_contractor_index") or 0)
    if idx < 0:
        idx = 0
    if queue and idx >= len(queue):
        idx = len(queue) - 1
    out["job"] = _serialize_batch(batch)
    out["queue"] = queue
    out["contractors"] = queue
    out["current_contractor_index"] = idx
    out["current_contractor_name"] = queue[idx]["name"] if 0 <= idx < len(queue) else None
    out["current_contractor_progress"] = f"{max(0, idx + 1)} / {len(queue)}" if queue else "0 / 0"
    actions = _derive_next_actions(batch, out)
    out["next_allowed_actions"] = actions
    out["next_action_label"] = _derive_next_action_label(actions)
    return out


@router.get("", summary="List documents")
def list_documents(
    contractor_id: UUID | None = None,
    storage_data_table: str | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    stmt = (
        select(Document)
        .join(DocumentType, DocumentType.id == Document.document_type_id)
        .where(Document.deleted_at.is_(None), DocumentType.deleted_at.is_(None))
        .order_by(Document.created_at.desc())
        .limit(limit)
    )
    if contractor_id:
        stmt = stmt.where(Document.owner_kind == "contractor", Document.owner_id == contractor_id)
    if storage_data_table:
        wanted = normalize_storage_table(str(storage_data_table).strip().lower())
        storage_values = {wanted}
        if wanted == STORAGE_SUSCHEINE:
            storage_values.add(LEGACY_STORAGE_DOCUMENTS)
        stmt = stmt.where(
            DocumentType.storage_data_table.in_(storage_values)
            | (
                (DocumentType.storage_data_table.is_(None))
                & (DocumentType.storage_target_table.in_(storage_values))
            )
        )
    rows = db.execute(stmt).scalars().all()
    import_item_ids = [r.import_item_id for r in rows if r.import_item_id]
    import_items: dict[Any, ImportItem] = {}
    if import_item_ids:
        import_rows = db.execute(
            select(ImportItem).where(ImportItem.id.in_(import_item_ids))
        ).scalars().all()
        import_items = {row.id: row for row in import_rows}
    return [
        {
            "id": str(r.id),
            "document_type_id": str(r.document_type_id),
            "original_filename": r.original_filename,
            "new_filename": r.new_filename,
            "mime_type": r.mime_type,
            "size_bytes": r.size_bytes,
            "owner_kind": r.owner_kind,
            "owner_id": str(r.owner_id) if r.owner_id else None,
            "valid_from": r.valid_from.isoformat() if r.valid_from else None,
            "valid_until": r.valid_until.isoformat() if r.valid_until else None,
            "reference_no": r.reference_no,
            "content_hash": r.content_hash,
            "sharepoint_item_id": r.sharepoint_item_id,
            "sharepoint_copy_status": r.sharepoint_copy_status,
            "sharepoint_copy_attempts": r.sharepoint_copy_attempts,
            "sharepoint_copy_last_error": r.sharepoint_copy_last_error,
            "sharepoint_copy_last_attempt_at": r.sharepoint_copy_last_attempt_at.isoformat() if r.sharepoint_copy_last_attempt_at else None,
            "sharepoint_copy_next_retry_at": r.sharepoint_copy_next_retry_at.isoformat() if r.sharepoint_copy_next_retry_at else None,
            "sharepoint_web_url": _sharepoint_url_from_notes(r.notes),
            "review_status": r.review_status,
            "status": r.status,
            "source": r.source,
            "ocr_text": r.ocr_text,
            "translation_text_de": r.translation_text_de,
            "raw_payload": (import_items.get(r.import_item_id).raw_payload if r.import_item_id and import_items.get(r.import_item_id) else None),
            "extracted": (import_items.get(r.import_item_id).extracted if r.import_item_id and import_items.get(r.import_item_id) else None),
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


def _serialize_document_list_item(
    db: Session,
    r: Document,
    *,
    import_items: dict[Any, ImportItem] | None = None,
    include_file_status: bool = False,
) -> dict[str, Any]:
    payload = {
        "id": str(r.id),
        "document_type_id": str(r.document_type_id),
        "original_filename": r.original_filename,
        "new_filename": r.new_filename,
        "mime_type": r.mime_type,
        "size_bytes": r.size_bytes,
        "owner_kind": r.owner_kind,
        "owner_id": str(r.owner_id) if r.owner_id else None,
        "valid_from": r.valid_from.isoformat() if r.valid_from else None,
        "valid_until": r.valid_until.isoformat() if r.valid_until else None,
        "issue_date": r.issue_date.isoformat() if r.issue_date else None,
        "reference_no": r.reference_no,
        "content_hash": r.content_hash,
        "sharepoint_item_id": r.sharepoint_item_id,
        "sharepoint_copy_status": r.sharepoint_copy_status,
        "sharepoint_copy_attempts": r.sharepoint_copy_attempts,
        "sharepoint_copy_last_error": r.sharepoint_copy_last_error,
        "sharepoint_copy_last_attempt_at": r.sharepoint_copy_last_attempt_at.isoformat() if r.sharepoint_copy_last_attempt_at else None,
        "sharepoint_copy_next_retry_at": r.sharepoint_copy_next_retry_at.isoformat() if r.sharepoint_copy_next_retry_at else None,
        "sharepoint_web_url": _sharepoint_url_from_notes(r.notes),
        "review_status": r.review_status,
        "status": r.status,
        "source": r.source,
        "ocr_text": _strip_markdown_bold(r.ocr_text),
        "translation_text_de": _strip_markdown_bold(r.translation_text_de),
        "file_path": r.file_path,
        "raw_payload": (import_items.get(r.import_item_id).raw_payload if import_items and r.import_item_id and import_items.get(r.import_item_id) else None),
        "extracted": (import_items.get(r.import_item_id).extracted if import_items and r.import_item_id and import_items.get(r.import_item_id) else None),
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }
    if include_file_status:
        resolved = file_resolver.resolve_document_file(r, db=db)
        payload["file_exists"] = resolved.exists
        payload["file_status"] = classify_document_file_status(r, resolved)
        payload["resolved_file_path"] = str(resolved.path) if resolved.path else None
        payload["resolved_file_source"] = resolved.source
    return payload


def _strip_markdown_bold(text: str | None) -> str | None:
    if text is None:
        return None
    cleaned = str(text).replace("**", "")
    return cleaned if cleaned else None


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


@router.get("/document-types", summary="List document types")
def list_document_types(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = db.execute(select(DocumentType).order_by(DocumentType.code.asc())).scalars().all()
    return [
        {
            "id": str(r.id),
            "code": r.code,
            "label_de": r.label_de,
            "file_format": r.file_format,
            "storage_target_table": r.storage_target_table,
            "storage_data_table": r.storage_data_table or r.storage_target_table or "documents",
            "has_expiry": r.has_expiry,
            "is_mandatory_default": r.is_mandatory_default,
            "allowed_entity_kinds": list(r.allowed_entity_kinds or []) or None,
        }
        for r in rows
    ]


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
        "value_gross_euro": float(row.value_gross_euro) if row.value_gross_euro is not None else None,
        "value_net_euro": float(row.value_net_euro) if row.value_net_euro is not None else None,
        "value_vat_euro": float(row.value_vat_euro) if row.value_vat_euro is not None else None,
        "value_vat_percent": float(row.value_vat_percent) if row.value_vat_percent is not None else None,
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
    }


@router.get("/invoices", summary="List invoice domain rows")
def list_document_invoices(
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
        limit=limit,
    )
    doc_ids = [row.document_id for row in rows if row.document_id]
    docs_by_id: dict[UUID, Document] = {}
    if doc_ids:
        docs = db.execute(select(Document).where(Document.id.in_(doc_ids), Document.deleted_at.is_(None))).scalars().all()
        docs_by_id = {doc.id: doc for doc in docs}
    return [_serialize_document_invoice(db, row, document_row=docs_by_id.get(row.document_id)) for row in rows]


@router.get("/{document_id}/invoice", summary="Get invoice domain row by document")
def get_document_invoice(
    document_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    row = document_invoices.get_invoice_by_document_id(db, document_id=document_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Invoice metadata not found")
    doc = db.get(Document, document_id)
    return _serialize_document_invoice(db, row, document_row=doc)


@router.get("/invoices/{invoice_id}/file", summary="Get invoice file")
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


@router.delete("/invoices/{invoice_id}", summary="Soft-delete invoice row")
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


@router.put("/invoices/{invoice_id}", summary="Update invoice metadata by invoice id")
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
        detail = str(exc)
        if detail.startswith("invoice_validation_error::"):
            field_blob = detail.split("::", 1)[1]
            try:
                field_errors = json.loads(field_blob)
            except Exception:
                field_errors = {"_error": "invalid_validation_payload"}
            raise HTTPException(status_code=400, detail={"code": "invoice_validation_error", "fields": field_errors}) from exc
        if detail in {
            "Unsupported sender_type",
            "sender_reference_id_missing",
            "sender_type_required_for_sender_reference_id",
            "sender_reference_id_must_be_uuid",
            "sender_reference_id_not_found_for_sender_type",
            "Unsupported classification_status",
        }:
            raise HTTPException(status_code=400, detail=detail) from exc
        raise HTTPException(status_code=404, detail=detail) from exc
    doc = db.get(Document, row.document_id) if row.document_id else None
    return _serialize_document_invoice(db, row, document_row=doc)


@router.put("/{document_id}/invoice", summary="Create or update invoice metadata by document")
def upsert_document_invoice(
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
        if detail in {
            "Unsupported sender_type",
            "sender_reference_id_missing",
            "sender_type_required_for_sender_reference_id",
            "sender_reference_id_must_be_uuid",
            "sender_reference_id_not_found_for_sender_type",
            "Unsupported classification_status",
        }:
            raise HTTPException(status_code=400, detail=detail) from exc
        raise HTTPException(status_code=404, detail=detail) from exc
    doc = db.get(Document, document_id)
    return _serialize_document_invoice(db, row, document_row=doc)


@router.post("/commit", summary="Commit classified document via doc-type router")
def commit_document(
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Standard commit entrypoint: routes to commit_for_doctype by document_type_code."""
    doc_type_code = str(payload.get("document_type_code") or "").strip()
    if not doc_type_code:
        raise HTTPException(status_code=400, detail="document_type_code_required")

    decision_payload = payload.get("decision") or {}
    accepted_fields = dict(decision_payload.get("accepted_fields") or payload.get("accepted_fields") or {})
    from app.services.matchers.types import Decision

    decision = Decision(
        doc_type_code=str(decision_payload.get("doc_type_code") or doc_type_code),
        accepted_fields=accepted_fields,
        required_missing=list(decision_payload.get("required_missing") or []),
        validation_flags=list(decision_payload.get("validation_flags") or []),
    )

    document_id_raw = payload.get("document_id")
    document_row = db.get(Document, UUID(str(document_id_raw))) if document_id_raw else None
    if document_row is None and not payload.get("file_path"):
        raise HTTPException(status_code=400, detail="document_id_or_file_path_required")

    target = CommitTarget(
        scope=str(payload.get("scope") or "committed"),
        owner_kind=str(payload.get("owner_kind") or (document_row.owner_kind if document_row else None) or ""),
        owner_id=UUID(str(payload.get("owner_id"))) if payload.get("owner_id") else (document_row.owner_id if document_row else None),
        file_path=str(payload.get("file_path") or (document_row.file_path if document_row else "") or ""),
        original_filename=str(payload.get("original_filename") or (document_row.original_filename if document_row else "") or ""),
        mime_type=str(payload.get("mime_type") or (document_row.mime_type if document_row else "") or ""),
        content_hash=str(payload.get("content_hash") or (document_row.content_hash if document_row else "") or ""),
        ocr_text=str(payload.get("ocr_text") or (document_row.ocr_text if document_row else "") or ""),
        notes=str(payload.get("notes") or "") or None,
    )

    if not decision.accepted_fields and (target.ocr_text or target.file_path):
        text = target.ocr_text or ""
        refreshed = evaluate_for_doctype(
            InputContext(doc_type_code=doc_type_code, text_original=text, text_german=text),
            db=db,
        )
        decision = refreshed

    result = commit_for_doctype(
        db,
        doc_type_code=doc_type_code,
        decision=decision,
        target=target,
        user_fields=dict(payload.get("user_fields") or {}),
    )
    if result.status == "blocked":
        raise HTTPException(
            status_code=409,
            detail={
                "message": result.message or "commit_not_eligible",
                "details": result.details,
            },
        )
    if result.skipped and result.status == "unsupported":
        raise HTTPException(status_code=400, detail=result.message or "commit_unsupported")
    db.commit()
    return {
        "status": result.status,
        "document_id": str(result.document_id) if result.document_id else None,
        "message": result.message,
        "details": result.details,
    }


@router.post("/{document_id}/invoice/push", summary="Push invoice metadata to Buchhaltungsbutler")
def push_document_invoice(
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
    return {
        "ok": True,
        "invoice": _serialize_document_invoice(db, row, document_row=db.get(Document, document_id)),
        "remote_response": remote_response,
    }



@router.post("/{document_id}/invoice/hydrate-missing", summary="Removed — use repair scripts", deprecated=True)
def hydrate_document_invoice_missing(
    document_id: UUID,
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    raise HTTPException(
        status_code=410,
        detail="hydrate-missing removed; use backend/scripts/repair_invoice_data_standalone.py",
    )


@router.post("/invoices/hydrate-missing", summary="Removed — use repair scripts", deprecated=True)
def hydrate_missing_invoice_batch(
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    raise HTTPException(
        status_code=410,
        detail="hydrate-missing removed; use backend/scripts/repair_invoice_data_standalone.py",
    )


@router.get("/invoices/consistency", summary="Diagnose invoice DB/file consistency")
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


@router.get("/invoices/sharepoint-copy-status", summary="List invoice SharePoint copy queue status")
def invoice_sharepoint_copy_status(
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    now = datetime.now(UTC)
    rows = db.execute(
        select(Document)
        .join(DocumentInvoice, DocumentInvoice.document_id == Document.id)
        .where(
            Document.deleted_at.is_(None),
            DocumentInvoice.deleted_at.is_(None),
        )
        .order_by(Document.updated_at.desc())
        .limit(limit)
    ).scalars().all()
    invoice_rows = db.execute(
        select(DocumentInvoice)
        .where(
            DocumentInvoice.deleted_at.is_(None),
            DocumentInvoice.document_id.is_(None),
            DocumentInvoice.file_path.is_not(None),
        )
        .order_by(DocumentInvoice.updated_at.desc())
        .limit(limit)
    ).scalars().all()
    status_counts: dict[str, int] = {}
    items: list[dict[str, Any]] = []
    retry_due_count = 0
    queue_count = 0
    for doc in rows:
        status = str(doc.sharepoint_copy_status or "pending")
        status_counts[status] = int(status_counts.get(status) or 0) + 1
        if status in {"pending", "failed"}:
            queue_count += 1
            if doc.sharepoint_copy_next_retry_at is None or doc.sharepoint_copy_next_retry_at <= now:
                retry_due_count += 1
        items.append(
            {
                "document_id": str(doc.id),
                "invoice_id": None,
                "file_path": doc.file_path,
                "new_filename": doc.new_filename,
                "original_filename": doc.original_filename,
                "status": status,
                "attempts": int(doc.sharepoint_copy_attempts or 0),
                "last_error": doc.sharepoint_copy_last_error,
                "last_attempt_at": doc.sharepoint_copy_last_attempt_at.isoformat() if doc.sharepoint_copy_last_attempt_at else None,
                "next_retry_at": doc.sharepoint_copy_next_retry_at.isoformat() if doc.sharepoint_copy_next_retry_at else None,
                "sharepoint_item_id": doc.sharepoint_item_id,
            }
        )
    for invoice in invoice_rows:
        meta = _invoice_sharepoint_meta_from_notes(invoice.notes)
        status = str(meta.get("sharepoint_copy_status") or "pending")
        status_counts[status] = int(status_counts.get(status) or 0) + 1
        if status in {"pending", "failed"}:
            queue_count += 1
            retry_due_count += 1
        items.append(
            {
                "document_id": None,
                "invoice_id": str(invoice.id),
                "file_path": invoice.file_path,
                "new_filename": invoice.new_filename,
                "original_filename": invoice.original_filename,
                "status": status,
                "attempts": int(meta.get("sharepoint_copy_attempts") or 0),
                "last_error": meta.get("sharepoint_copy_last_error"),
                "last_attempt_at": None,
                "next_retry_at": None,
                "sharepoint_item_id": meta.get("sharepoint_item_id"),
            }
        )
    return {
        "counts": status_counts,
        "queue_count": int(queue_count),
        "retry_due_count": int(retry_due_count),
        "items": items,
    }


@router.post("/invoices/sharepoint-copy-retry", summary="Retry pending invoice SharePoint copies")
def retry_invoice_sharepoint_copy(
    payload: dict[str, Any] | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    data = payload or {}
    limit = int(data.get("limit") or 50)
    out = email_stage.process_pending_sharepoint_invoice_copies(db, limit=limit)
    db.commit()
    return {"ok": True, **out}


@router.get("/contractor-certificate-status")
def certificate_status(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return document_import.certificate_status_for_contractors(db)


@router.get("/matrix")
def matrix(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    return document_import.full_document_matrix(db)


@router.get("/dashboard/expiring-certificates", summary="Dashboard list for expiring/expired certificates")
def dashboard_expiring_certificates(
    within_days: int = Query(default=30, ge=1, le=365),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    return document_import.expiring_certificates_dashboard(
        db,
        within_days=within_days,
        limit=limit,
    )


@router.get("/suscheine", summary="List SU Scheine (storage_data_table=documents)")
def list_suscheine(
    owner_kind: str | None = None,
    contractor_id: UUID | None = None,
    document_type_id: UUID | None = None,
    q: str | None = None,
    limit: int = Query(default=1000, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    stmt = (
        select(Document)
        .join(DocumentType, DocumentType.id == Document.document_type_id)
        .where(Document.deleted_at.is_(None), DocumentType.deleted_at.is_(None))
        .where(
            (DocumentType.storage_data_table.in_([STORAGE_SUSCHEINE, LEGACY_STORAGE_DOCUMENTS]))
            | (
                (DocumentType.storage_data_table.is_(None))
                & (DocumentType.storage_target_table.in_([STORAGE_SUSCHEINE, LEGACY_STORAGE_DOCUMENTS]))
            )
        )
        .order_by(Document.created_at.desc())
        .limit(limit)
    )
    if contractor_id:
        stmt = stmt.where(Document.owner_kind == "contractor", Document.owner_id == contractor_id)
    if owner_kind and owner_kind != "all":
        stmt = stmt.where(Document.owner_kind == owner_kind)
    if document_type_id:
        stmt = stmt.where(Document.document_type_id == document_type_id)
    rows = db.execute(stmt).scalars().all()
    import_item_ids = [r.import_item_id for r in rows if r.import_item_id]
    import_items: dict[Any, ImportItem] = {}
    if import_item_ids:
        import_rows = db.execute(select(ImportItem).where(ImportItem.id.in_(import_item_ids))).scalars().all()
        import_items = {row.id: row for row in import_rows}
    query = str(q or "").strip().lower()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = _serialize_document_list_item(db, row, import_items=import_items, include_file_status=True)
        if query:
            owner_name = documents_overview._owner_label(db, row.owner_kind, row.owner_id)
            haystack = " ".join(
                [
                    str(item.get("original_filename") or ""),
                    str(item.get("reference_no") or ""),
                    str(item.get("ocr_text") or ""),
                    str(item.get("translation_text_de") or ""),
                    str(item.get("owner_kind") or ""),
                    str(owner_name or ""),
                ]
            ).lower()
            if query not in haystack:
                continue
        out.append(item)
    return out


@router.get("/suscheine/path-audit", summary="Audit Scheine file paths and SharePoint filenames")
def suscheine_path_audit(
    sample_limit: int = Query(default=200, ge=10, le=2000),
    check_sharepoint: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    return audit_scheine_paths(db, sample_limit=sample_limit, check_sharepoint=check_sharepoint)


@router.get("/overview", summary="Unified file document overview (documents + invoices)")
def list_documents_overview_route(
    owner_kind: str | None = None,
    owner_id: str | None = None,
    document_type_id: UUID | None = None,
    document_type_code: str | None = None,
    entity_kind: str | None = None,
    file_status: str | None = None,
    q: str | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    parsed_owner_id = None
    if owner_id:
        try:
            parsed_owner_id = UUID(str(owner_id))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="owner_id_must_be_uuid") from exc
    return documents_overview.list_documents_overview(
        db,
        owner_kind=owner_kind,
        owner_id=parsed_owner_id,
        document_type_id=document_type_id,
        document_type_code=document_type_code,
        entity_kind=entity_kind,
        file_status=file_status,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.patch("/{document_id}", summary="Patch document metadata (scheine dates/type)")
def patch_document_metadata(
    document_id: UUID,
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    row = db.get(Document, document_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="document_not_found")
    data = payload or {}
    if "valid_from" in data:
        raw = data.get("valid_from")
        row.valid_from = date.fromisoformat(str(raw)) if raw else None
    if "issue_date" in data:
        raw = data.get("issue_date")
        row.issue_date = date.fromisoformat(str(raw)) if raw else None
    if "valid_until" in data:
        raw = data.get("valid_until")
        row.valid_until = date.fromisoformat(str(raw)) if raw else None
    if "document_type_id" in data and data.get("document_type_id"):
        try:
            row.document_type_id = UUID(str(data["document_type_id"]))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="document_type_id_must_be_uuid") from exc
    if "reference_no" in data:
        raw_ref = data.get("reference_no")
        row.reference_no = str(raw_ref).strip() or None if raw_ref is not None else row.reference_no
    db.commit()
    db.refresh(row)
    return {
        "ok": True,
        "id": str(row.id),
        "valid_from": row.valid_from.isoformat() if row.valid_from else None,
        "valid_until": row.valid_until.isoformat() if row.valid_until else None,
        "issue_date": row.issue_date.isoformat() if row.issue_date else None,
        "document_type_id": str(row.document_type_id),
        "reference_no": row.reference_no,
    }


@router.get("/{document_id}/file", summary="Get document file")
def get_document_file(
    document_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user_from_bearer_or_query),
) -> FileResponse:
    row = db.get(Document, document_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Document not found")
    resolved = file_resolver.resolve_document_file(row, db=db)
    return file_resolver.build_file_response(resolved, not_found_detail="Document file missing on server")


@router.post("/import-jobs/preflight")
def preflight_import(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    return document_import.get_directory_preview(db, settings.sharepoint_import_default_url)


@router.post("/import-jobs")
def create_import_job(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    batch = document_import.create_import_job(db, user.id, settings.sharepoint_import_default_url)
    _, state = document_import.get_job_state(db, batch.id)
    return {"id": str(batch.id), **_enrich_state_for_ui(state, batch)}


@router.get("/import-jobs/{job_id}")
def get_import_job(
    job_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        batch, state = document_import.get_job_state(db, job_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _enrich_state_for_ui(state, batch)


@router.post("/import-jobs/{job_id}/advance")
def advance_import_job(
    job_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        batch, state = document_import.advance_job(db, job_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _enrich_state_for_ui(state, batch)


@router.post("/import-jobs/{job_id}/run-contractor/{queue_index}")
def run_import_contractor(
    job_id: UUID,
    queue_index: int,
    payload: dict[str, Any] | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    payload = payload or {}
    try:
        batch, state = document_import.run_contractor(
            db,
            job_id,
            queue_index,
            skip_committed_sharepoint_files=bool(payload.get("skip_committed_sharepoint_files")),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _enrich_state_for_ui(state, batch)


@router.post("/import-jobs/{job_id}/pause")
def pause_import_job(
    job_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        batch = document_import.pause_job(db, job_id)
        _, state = document_import.get_job_state(db, job_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _enrich_state_for_ui(state, batch)


@router.post("/import-jobs/{job_id}/resume")
def resume_import_job(
    job_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        batch = document_import.resume_job(db, job_id)
        _, state = document_import.get_job_state(db, job_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _enrich_state_for_ui(state, batch)


@router.post("/import-jobs/{job_id}/manual-match")
def manual_match_import_folder(
    job_id: UUID,
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    folder_name = str(payload.get("folder_name") or "").strip()
    contractor_id = payload.get("contractor_id")
    if not folder_name or not contractor_id:
        raise HTTPException(status_code=400, detail="folder_name and contractor_id required")
    try:
        batch, state = document_import.manual_match_folder(db, job_id, folder_name, UUID(str(contractor_id)))
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _enrich_state_for_ui(state, batch)


@router.get("/import-candidates")
def list_import_candidates(
    batch_id: UUID | None = None,
    contractor_name: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = document_import.list_candidates(db, batch_id=batch_id, contractor_name=contractor_name)
    return [
        {
            "id": str(r.id),
            "batch_id": str(r.batch_id),
            "raw_payload": r.raw_payload,
            "extracted": r.extracted,
            "review_status": r.review_status,
            "conflict_reason": r.conflict_reason,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        }
        for r in rows
    ]


@router.get("/import-candidates/{candidate_id}/preview")
def preview_import_candidate(
    candidate_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user_from_bearer_or_query),
) -> FileResponse:
    row = db.get(ImportItem, candidate_id)
    if not row:
        raise HTTPException(status_code=404, detail="Import candidate not found")

    raw = row.raw_payload if isinstance(row.raw_payload, dict) else {}
    temp_file_path = raw.get("temp_file_path")
    if not temp_file_path:
        raise HTTPException(status_code=404, detail="Preview file not available")

    file_path = Path(str(temp_file_path))
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Preview file missing on server")

    filename = str(raw.get("original_filename") or f"{candidate_id}.pdf")
    return FileResponse(
        path=str(file_path),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.patch("/import-candidates/{candidate_id}")
def patch_import_candidate(
    candidate_id: UUID,
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    patch = dict(payload or {})
    for key in ("issue_date", "expiry_date"):
        if patch.get(key):
            try:
                patch[key] = date.fromisoformat(str(patch[key]))
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"Invalid {key}") from exc
    try:
        row = document_import.patch_candidate(db, candidate_id, patch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "id": str(row.id),
        "batch_id": str(row.batch_id),
        "raw_payload": row.raw_payload,
        "extracted": row.extracted,
        "review_status": row.review_status,
        "conflict_reason": row.conflict_reason,
    }


@router.delete("/import-candidates/{candidate_id}")
def delete_import_candidate(
    candidate_id: UUID,
    batch_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        document_import.delete_import_candidate(db, batch_id, candidate_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@router.post("/import-candidates/merge")
def merge_candidates(
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        batch_id = UUID(str(payload.get("batch_id")))
        candidate_ids = [UUID(str(x)) for x in (payload.get("candidate_ids") or [])]
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Invalid batch_id/candidate_ids") from exc
    try:
        group_id = document_import.merge_candidates_into_group(db, batch_id, candidate_ids)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"page_group_id": group_id}


@router.post("/import-candidates/unmerge")
def unmerge_candidates(
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        batch_id = UUID(str(payload.get("batch_id")))
        page_group_id = str(payload.get("page_group_id") or "")
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Invalid batch_id/page_group_id") from exc
    try:
        count = document_import.unmerge_group(db, batch_id, page_group_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"unmerged_count": count}


@router.post("/import-candidates/commit")
def commit_candidates(
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        batch_id = UUID(str(payload.get("batch_id")))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Invalid batch_id") from exc
    contractor_name = payload.get("contractor_name")
    try:
        created = document_import.commit_candidates(db, batch_id, contractor_name=contractor_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"created": created}


@router.get("/import-migration/preview")
def import_migration_preview(
    limit: int = Query(default=200, ge=1, le=1000),
    after_document_id: UUID | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    candidates = preview_candidates(
        db,
        limit=limit,
        after_document_id=after_document_id,
    )
    return {
        "count": len(candidates),
        "items": [
            {
                "document_id": str(c.document_id),
                "contractor_name": c.contractor_name,
                "db_filename": c.db_filename,
                "sharepoint_filename": c.sharepoint_filename,
                "target_name": c.target_name,
                "can_apply": c.can_apply,
                "issue": c.issue,
            }
            for c in candidates
        ],
    }


@router.post("/import-migration/apply")
def import_migration_apply(
    payload: dict[str, Any] | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    payload = payload or {}
    limit = int(payload.get("limit") or 200)
    if limit < 1 or limit > 1000:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 1000")

    after_document_id = None
    if payload.get("after_document_id"):
        try:
            after_document_id = UUID(str(payload["after_document_id"]))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="invalid after_document_id") from exc

    doc_ids: list[UUID] = []
    for raw in (payload.get("document_ids") or []):
        try:
            doc_ids.append(UUID(str(raw)))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"invalid document_id: {raw}") from exc

    outcome = apply_sync(
        db,
        document_ids=doc_ids or None,
        limit=limit,
        after_document_id=after_document_id,
    )
    return outcome

