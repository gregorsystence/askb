"""Upsert helpers for typed document storage tables (timesheets, contracts, orders)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_bank_statement import DocumentBankStatement
from app.models.document_contract import DocumentContract
from app.models.document_order import DocumentOrder
from app.models.document_timesheet import DocumentTimesheet


def _safe_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _safe_decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None


def _apply_common_fields(row: Any, payload: dict[str, Any], *, source_stage_item_id: UUID | None, source_email_id: UUID | None) -> None:
    row.storage_data_table = str(payload.get("storage_data_table") or row.storage_data_table or "").strip() or row.storage_data_table
    if payload.get("file_path"):
        row.file_path = str(payload.get("file_path"))
    if payload.get("original_filename"):
        row.original_filename = str(payload.get("original_filename"))
    if payload.get("new_filename"):
        row.new_filename = str(payload.get("new_filename"))
    if payload.get("mime_type"):
        row.mime_type = str(payload.get("mime_type"))
    if payload.get("size_bytes") is not None:
        try:
            row.size_bytes = int(payload.get("size_bytes"))
        except Exception:
            pass
    if payload.get("content_hash"):
        row.content_hash = str(payload.get("content_hash"))
    for key in ("source_file_path", "source_original_filename", "source_mime_type"):
        if key in payload:
            setattr(row, key, payload.get(key))
    if "sender_type" in payload:
        row.sender_type = str(payload.get("sender_type") or "").strip() or None
    if "sender_reference_id" in payload:
        row.sender_reference_id = str(payload.get("sender_reference_id") or "").strip() or None
    if "mandant_id" in payload:
        raw = payload.get("mandant_id")
        if raw in (None, ""):
            row.mandant_id = None
        else:
            row.mandant_id = UUID(str(raw))
    if "document_text_original" in payload:
        row.document_text_original = payload.get("document_text_original")
    if "document_text_german" in payload:
        row.document_text_german = payload.get("document_text_german")
    if "mailbox" in payload:
        row.mailbox = str(payload.get("mailbox") or "").strip() or None
    if "message_id_o365" in payload:
        row.message_id_o365 = str(payload.get("message_id_o365") or "").strip() or None
    if "notes" in payload:
        row.notes = payload.get("notes")
    if source_stage_item_id is not None:
        row.source_stage_item_id = source_stage_item_id
    if source_email_id is not None:
        row.source_email_id = source_email_id


def upsert_timesheet_by_storage_payload(
    db: Session,
    *,
    payload: dict[str, Any],
    source_stage_item_id: UUID | None = None,
    source_email_id: UUID | None = None,
) -> DocumentTimesheet:
    content_hash = str(payload.get("content_hash") or "").strip()
    if not content_hash:
        raise ValueError("content_hash_required")
    row = db.execute(
        select(DocumentTimesheet)
        .where(DocumentTimesheet.content_hash == content_hash, DocumentTimesheet.deleted_at.is_(None))
        .order_by(DocumentTimesheet.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        row = DocumentTimesheet(content_hash=content_hash, storage_data_table="documents_timesheets")
        db.add(row)
        db.flush()
    _apply_common_fields(row, payload, source_stage_item_id=source_stage_item_id, source_email_id=source_email_id)
    if "period_start" in payload:
        row.period_start = _safe_date(payload.get("period_start"))
    if "period_end" in payload:
        row.period_end = _safe_date(payload.get("period_end"))
    if "hours_total" in payload:
        row.hours_total = _safe_decimal(payload.get("hours_total"))
    if "worker_name" in payload:
        row.worker_name = str(payload.get("worker_name") or "").strip() or None
    if "document_subtype" in payload:
        row.document_subtype = str(payload.get("document_subtype") or "").strip() or None
    if "document_group_id" in payload:
        raw = payload.get("document_group_id")
        if raw in (None, ""):
            row.document_group_id = None
        else:
            try:
                row.document_group_id = UUID(str(raw))
            except (ValueError, TypeError):
                row.document_group_id = None
    if "page_index" in payload and payload.get("page_index") is not None:
        try:
            row.page_index = int(payload.get("page_index"))
        except (ValueError, TypeError):
            pass
    if "page_count" in payload and payload.get("page_count") is not None:
        try:
            row.page_count = int(payload.get("page_count"))
        except (ValueError, TypeError):
            pass
    db.flush()
    return row


def upsert_contract_by_storage_payload(
    db: Session,
    *,
    payload: dict[str, Any],
    source_stage_item_id: UUID | None = None,
    source_email_id: UUID | None = None,
) -> DocumentContract:
    content_hash = str(payload.get("content_hash") or "").strip()
    if not content_hash:
        raise ValueError("content_hash_required")
    row = db.execute(
        select(DocumentContract)
        .where(DocumentContract.content_hash == content_hash, DocumentContract.deleted_at.is_(None))
        .order_by(DocumentContract.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        row = DocumentContract(content_hash=content_hash, storage_data_table="documents_contracts")
        db.add(row)
        db.flush()
    _apply_common_fields(row, payload, source_stage_item_id=source_stage_item_id, source_email_id=source_email_id)
    if "contract_number" in payload:
        row.contract_number = str(payload.get("contract_number") or "").strip() or None
    if "contract_part" in payload:
        row.contract_part = str(payload.get("contract_part") or "").strip() or None
    if "contract_date" in payload:
        row.contract_date = _safe_date(payload.get("contract_date"))
    if "contract_until" in payload:
        row.contract_until = _safe_date(payload.get("contract_until"))
    if "contract_name" in payload:
        row.contract_name = str(payload.get("contract_name") or "").strip() or None
    if "contract_subtype" in payload:
        row.contract_subtype = str(payload.get("contract_subtype") or "").strip() or None
    if "project_number" in payload:
        row.project_number = str(payload.get("project_number") or "").strip() or None
    if "signature_status" in payload:
        row.signature_status = str(payload.get("signature_status") or "").strip() or None
    if "signature_source" in payload:
        row.signature_source = str(payload.get("signature_source") or "").strip() or None
    if "party_bucket" in payload:
        row.party_bucket = str(payload.get("party_bucket") or "").strip() or None
    if "value_net_euro" in payload:
        row.value_net_euro = _safe_decimal(payload.get("value_net_euro"))
    if "value_vat_percent" in payload:
        row.value_vat_percent = _safe_decimal(payload.get("value_vat_percent"))
    if "value_vat_euro" in payload:
        row.value_vat_euro = _safe_decimal(payload.get("value_vat_euro"))
    if "value_gross_euro" in payload:
        row.value_gross_euro = _safe_decimal(payload.get("value_gross_euro"))
    if "parent_contract_id" in payload:
        raw = payload.get("parent_contract_id")
        row.parent_contract_id = None if raw in (None, "") else UUID(str(raw))
    if "superseded_by_id" in payload:
        raw = payload.get("superseded_by_id")
        row.superseded_by_id = None if raw in (None, "") else UUID(str(raw))
    if "is_superseded" in payload:
        row.is_superseded = bool(payload.get("is_superseded"))
    if "superseded_at" in payload:
        from datetime import datetime

        raw = payload.get("superseded_at")
        if raw in (None, ""):
            row.superseded_at = None
        elif isinstance(raw, datetime):
            row.superseded_at = raw
        else:
            try:
                row.superseded_at = datetime.fromisoformat(str(raw))
            except (ValueError, TypeError):
                row.superseded_at = None
    db.flush()
    return row


def upsert_order_by_storage_payload(
    db: Session,
    *,
    payload: dict[str, Any],
    source_stage_item_id: UUID | None = None,
    source_email_id: UUID | None = None,
) -> DocumentOrder:
    content_hash = str(payload.get("content_hash") or "").strip()
    if not content_hash:
        raise ValueError("content_hash_required")
    row = db.execute(
        select(DocumentOrder)
        .where(DocumentOrder.content_hash == content_hash, DocumentOrder.deleted_at.is_(None))
        .order_by(DocumentOrder.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        row = DocumentOrder(content_hash=content_hash, storage_data_table="documents_orders")
        db.add(row)
        db.flush()
    _apply_common_fields(row, payload, source_stage_item_id=source_stage_item_id, source_email_id=source_email_id)
    if "order_number" in payload:
        row.order_number = str(payload.get("order_number") or "").strip() or None
    if "project_number" in payload:
        row.project_number = str(payload.get("project_number") or "").strip() or None
    if "order_date" in payload:
        row.order_date = _safe_date(payload.get("order_date"))
    if "contract_number" in payload:
        row.contract_number = str(payload.get("contract_number") or "").strip() or None
    if "direction" in payload:
        raw_dir = str(payload.get("direction") or "").strip().lower()
        row.direction = raw_dir if raw_dir in {"received", "sent"} else None
    if "value_net_euro" in payload:
        row.value_net_euro = _safe_decimal(payload.get("value_net_euro"))
    if "value_vat_percent" in payload:
        row.value_vat_percent = _safe_decimal(payload.get("value_vat_percent"))
    if "value_vat_euro" in payload:
        row.value_vat_euro = _safe_decimal(payload.get("value_vat_euro"))
    if "value_gross_euro" in payload:
        row.value_gross_euro = _safe_decimal(payload.get("value_gross_euro"))
    if "service_period_start" in payload:
        row.service_period_start = _safe_date(payload.get("service_period_start"))
    if "service_period_end" in payload:
        row.service_period_end = _safe_date(payload.get("service_period_end"))
    if "construction_site_id" in payload:
        raw = payload.get("construction_site_id")
        row.construction_site_id = None if raw in (None, "") else UUID(str(raw))
    db.flush()
    return row


def _apply_bank_statement_fields(row: DocumentBankStatement, payload: dict[str, Any], *, source_stage_item_id: UUID | None, source_email_id: UUID | None) -> None:
    row.storage_data_table = str(payload.get("storage_data_table") or row.storage_data_table or "").strip() or row.storage_data_table
    if payload.get("file_path"):
        row.file_path = str(payload.get("file_path"))
    if payload.get("original_filename"):
        row.original_filename = str(payload.get("original_filename"))
    if payload.get("new_filename"):
        row.new_filename = str(payload.get("new_filename"))
    if payload.get("mime_type"):
        row.mime_type = str(payload.get("mime_type"))
    if payload.get("size_bytes") is not None:
        try:
            row.size_bytes = int(payload.get("size_bytes"))
        except Exception:
            pass
    if payload.get("content_hash"):
        row.content_hash = str(payload.get("content_hash"))
    for key in ("source_file_path", "source_original_filename", "source_mime_type"):
        if key in payload:
            setattr(row, key, payload.get(key))
    if "mandant_id" in payload:
        raw = payload.get("mandant_id")
        row.mandant_id = None if raw in (None, "") else UUID(str(raw))
    if "bank_id" in payload:
        raw = payload.get("bank_id")
        row.bank_id = None if raw in (None, "") else UUID(str(raw))
    if "iban" in payload:
        row.iban = str(payload.get("iban") or "").strip() or None
    if "period_start" in payload:
        row.period_start = _safe_date(payload.get("period_start"))
    if "period_end" in payload:
        row.period_end = _safe_date(payload.get("period_end"))
    if "document_text_original" in payload:
        row.document_text_original = payload.get("document_text_original")
    if "document_text_german" in payload:
        row.document_text_german = payload.get("document_text_german")
    if "mailbox" in payload:
        row.mailbox = str(payload.get("mailbox") or "").strip() or None
    if "message_id_o365" in payload:
        row.message_id_o365 = str(payload.get("message_id_o365") or "").strip() or None
    if "notes" in payload:
        row.notes = payload.get("notes")
    if source_stage_item_id is not None:
        row.source_stage_item_id = source_stage_item_id
    if source_email_id is not None:
        row.source_email_id = source_email_id


def upsert_bank_statement_by_storage_payload(
    db: Session,
    *,
    payload: dict[str, Any],
    source_stage_item_id: UUID | None = None,
    source_email_id: UUID | None = None,
) -> DocumentBankStatement:
    content_hash = str(payload.get("content_hash") or "").strip()
    if not content_hash:
        raise ValueError("content_hash_required")
    row = db.execute(
        select(DocumentBankStatement)
        .where(DocumentBankStatement.content_hash == content_hash, DocumentBankStatement.deleted_at.is_(None))
        .order_by(DocumentBankStatement.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        row = DocumentBankStatement(content_hash=content_hash, storage_data_table="documents_bank_statements")
        db.add(row)
        db.flush()
    _apply_bank_statement_fields(row, payload, source_stage_item_id=source_stage_item_id, source_email_id=source_email_id)
    db.flush()
    return row


__all__ = [
    "upsert_bank_statement_by_storage_payload",
    "upsert_contract_by_storage_payload",
    "upsert_order_by_storage_payload",
    "upsert_timesheet_by_storage_payload",
]
