"""Service helpers for invoice domain metadata linked to documents."""
from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.contractor import Contractor
from app.models.customer import Customer
from app.models.document import Document
from app.models.document import DocumentType
from app.models.document_invoice import DocumentInvoice
from app.models.supplier import Supplier
from app.services.buchhaltungsbutler import BuchhaltungsButlerClient, BuchhaltungsButlerError


INVOICE_DOCUMENT_CODES = {
    "subcontractor_invoice",
    "supplier_invoice",
    "mahnung",
}
SENDER_TYPES = {"subunternehmer", "lieferant", "kunde"}
CLASSIFICATION_STATUSES = {"not_finalized", "finalized"}
STRICT_FINALIZE_REQUIRED_FIELDS = [
    "sender_company",
    "sender_street",
    "sender_hausnr",
    "sender_plz",
    "sender_city",
    "sender_country",
    "sender_email",
    "recipient_company",
    "recipient_street",
    "recipient_hausnr",
    "recipient_plz",
    "recipient_city",
    "recipient_country",
    "invoice_nr",
]


def _looks_like_uuid(value: str | None) -> bool:
    text = str(value or "").strip()
    return bool(text) and len(text) == 36


def _validate_sender_reference(db: Session, *, sender_type: str | None, sender_reference_id: str | None) -> None:
    sender = (sender_type or "").strip()
    ref = (sender_reference_id or "").strip()
    if not sender and not ref:
        return
    if sender and sender not in SENDER_TYPES:
        raise ValueError("Unsupported sender_type")
    if sender and not ref:
        return
    if ref and not sender:
        raise ValueError("sender_type_required_for_sender_reference_id")
    if not _looks_like_uuid(ref):
        raise ValueError("sender_reference_id_must_be_uuid")
    ref_uuid = UUID(ref)

    model_by_type = {
        "subunternehmer": Contractor,
        "lieferant": Supplier,
        "kunde": Customer,
    }
    model = model_by_type.get(sender)
    if model is None:
        raise ValueError("Unsupported sender_type")
    exists = db.execute(
        select(model.id).where(
            model.id == ref_uuid,
            model.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if exists is None:
        raise ValueError("sender_reference_id_not_found_for_sender_type")


def _apply_finalized_propagation(db: Session, row: DocumentInvoice) -> None:
    if row.classification_status != "finalized":
        return
    if not row.sender_type or not row.sender_reference_id:
        return
    doc = db.get(Document, row.document_id)
    if doc is None or doc.deleted_at is not None:
        return
    owner_kind_map = {
        "subunternehmer": "contractor",
        "lieferant": "supplier",
        "kunde": "customer",
    }
    owner_kind = owner_kind_map.get(row.sender_type)
    if owner_kind is None:
        return
    doc.owner_kind = owner_kind
    doc.owner_id = UUID(row.sender_reference_id)


def _safe_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    text = str(value).strip()
    if not text:
        return None
    cleaned = text.replace("\u00a0", " ")
    cleaned = cleaned.replace("€", "")
    cleaned = cleaned.replace("'", "")
    cleaned = cleaned.replace(" ", "")
    cleaned = cleaned.lower()
    cleaned = cleaned.replace("eur", "")
    cleaned = cleaned.replace("euro", "")
    cleaned = cleaned.replace("zł", "")
    cleaned = cleaned.replace("zl", "")
    cleaned = cleaned.replace("pln", "")
    cleaned = "".join(ch for ch in cleaned if ch in "0123456789,.-")
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    else:
        cleaned = cleaned.replace(",", ".")
    try:
        return Decimal(cleaned)
    except (InvalidOperation, ValueError):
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


def _is_valid_email(value: str | None) -> bool:
    text = str(value or "").strip()
    return bool(text) and ("@" in text) and ("." in text.split("@")[-1])


def _looks_numeric(value: Any) -> bool:
    return _safe_decimal(value) is not None


def _validate_invoice_fields_for_finalize(payload: dict[str, Any], row: DocumentInvoice) -> dict[str, str]:
    errors: dict[str, str] = {}
    status = str(payload.get("classification_status") or row.classification_status or "").strip()
    if status != "finalized":
        return errors
    for field in STRICT_FINALIZE_REQUIRED_FIELDS:
        value = payload.get(field) if field in payload else getattr(row, field, None)
        if str(value or "").strip() == "":
            errors[field] = "required"
    gross_value = payload.get("value_gross_euro") if "value_gross_euro" in payload else row.value_gross_euro
    total_value = payload.get("value_euro") if "value_euro" in payload else row.value_euro
    if not _looks_numeric(gross_value) and not _looks_numeric(total_value):
        errors["value_gross_euro"] = "required_numeric_or_value_euro"

    net_value = payload.get("value_net_euro") if "value_net_euro" in payload else row.value_net_euro
    vat_value = payload.get("value_vat_euro") if "value_vat_euro" in payload else row.value_vat_euro
    if net_value not in (None, "") and not _looks_numeric(net_value):
        errors["value_net_euro"] = "invalid_numeric"
    if vat_value not in (None, "") and not _looks_numeric(vat_value):
        errors["value_vat_euro"] = "invalid_numeric"
    sender_email = payload.get("sender_email") if "sender_email" in payload else row.sender_email
    if sender_email and not _is_valid_email(sender_email):
        errors["sender_email"] = "invalid_email"
    return errors


def _set_if_present(obj: DocumentInvoice, payload: dict[str, Any], field: str, *, fill_only_missing: bool = False) -> None:
    if field in payload:
        if fill_only_missing:
            current = getattr(obj, field, None)
            if current not in (None, ""):
                return
        setattr(obj, field, payload.get(field))


def _derive_tax_exchange(*, payload: dict[str, Any], row: DocumentInvoice) -> bool:
    if "tax_exchange" in payload:
        return bool(payload.get("tax_exchange"))
    vat_value = payload.get("value_vat_euro") if "value_vat_euro" in payload else row.value_vat_euro
    vat_dec = _safe_decimal(vat_value)
    if vat_dec is None:
        return True
    return bool(vat_dec == Decimal("0"))


def list_invoice_rows(
    db: Session,
    *,
    sender_type: str | None = None,
    invoice_type: str | None = None,
    paid_status: str | None = None,
    bb_sync_status: str | None = None,
    is_booked: bool | None = None,
    classification_status: str | None = None,
    sender_reference_id: str | None = None,
    limit: int = 200,
) -> list[DocumentInvoice]:
    stmt = select(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None)).order_by(DocumentInvoice.created_at.desc())
    if sender_type:
        stmt = stmt.where(DocumentInvoice.sender_type == sender_type)
    if invoice_type:
        stmt = stmt.where(DocumentInvoice.invoice_type == invoice_type)
    if paid_status:
        stmt = stmt.where(DocumentInvoice.paid_status == paid_status)
    if bb_sync_status:
        stmt = stmt.where(DocumentInvoice.bb_sync_status == bb_sync_status)
    if is_booked is not None:
        stmt = stmt.where(DocumentInvoice.is_booked == bool(is_booked))
    if classification_status:
        stmt = stmt.where(DocumentInvoice.classification_status == classification_status)
    if sender_reference_id:
        stmt = stmt.where(DocumentInvoice.sender_reference_id == sender_reference_id)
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

    fill_only_missing = bool(payload.get("_fill_only_missing", False))

    for field in (
        "sender_type",
        "sender_reference_id",
        "invoice_type",
        "paid_status",
        "classification_status",
        "classification_status_comment",
        "bb_sync_status",
        "bb_last_error",
        "bb_external_id",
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
        _set_if_present(row, payload, field, fill_only_missing=fill_only_missing)

    if "classification_status" in payload:
        status = str(payload.get("classification_status") or "").strip()
        if status not in CLASSIFICATION_STATUSES:
            raise ValueError("Unsupported classification_status")
        if not fill_only_missing or row.classification_status in (None, ""):
            row.classification_status = status
            row.classification_status_updated_at = datetime.now(UTC)
    if "classification_status_comment" in payload:
        if not fill_only_missing or row.classification_status_comment in (None, ""):
            row.classification_status_comment = str(payload.get("classification_status_comment") or "").strip() or None
            row.classification_status_updated_at = datetime.now(UTC)

    if "value_euro" in payload:
        if not fill_only_missing or row.value_euro is None:
            row.value_euro = _safe_decimal(payload.get("value_euro"))
    if "value_net_euro" in payload:
        if not fill_only_missing or row.value_net_euro is None:
            row.value_net_euro = _safe_decimal(payload.get("value_net_euro"))
    if "value_vat_euro" in payload:
        if not fill_only_missing or row.value_vat_euro is None:
            row.value_vat_euro = _safe_decimal(payload.get("value_vat_euro"))
    if "value_gross_euro" in payload:
        if not fill_only_missing or row.value_gross_euro is None:
            row.value_gross_euro = _safe_decimal(payload.get("value_gross_euro"))
    if row.value_gross_euro is None and row.value_euro is not None:
        row.value_gross_euro = row.value_euro
    if row.value_euro is None and row.value_gross_euro is not None:
        row.value_euro = row.value_gross_euro
    row.tax_exchange = _derive_tax_exchange(payload=payload, row=row)
    if "invoice_date" in payload:
        if not fill_only_missing or row.invoice_date is None:
            row.invoice_date = _safe_date(payload.get("invoice_date"))
    if "is_booked" in payload:
        row.is_booked = bool(payload.get("is_booked"))
    if "booked_at" in payload:
        booked_raw = payload.get("booked_at")
        if booked_raw in (None, ""):
            row.booked_at = None
        elif isinstance(booked_raw, datetime):
            row.booked_at = booked_raw
        else:
            try:
                row.booked_at = datetime.fromisoformat(str(booked_raw).replace("Z", "+00:00"))
            except Exception:
                row.booked_at = None
    if "bb_last_push_at" in payload:
        push_raw = payload.get("bb_last_push_at")
        if push_raw in (None, ""):
            row.bb_last_push_at = None
        elif isinstance(push_raw, datetime):
            row.bb_last_push_at = push_raw
        else:
            try:
                row.bb_last_push_at = datetime.fromisoformat(str(push_raw).replace("Z", "+00:00"))
            except Exception:
                row.bb_last_push_at = None

    field_errors = _validate_invoice_fields_for_finalize(payload, row)
    if field_errors:
        raise ValueError(f"invoice_validation_error::{json.dumps(field_errors)}")
    _validate_sender_reference(
        db,
        sender_type=row.sender_type,
        sender_reference_id=row.sender_reference_id,
    )
    _apply_finalized_propagation(db, row)
    if source_stage_item_id is not None:
        row.source_stage_item_id = source_stage_item_id
    if payload.get("notes") is not None:
        row.notes = str(payload["notes"])

    db.commit()
    db.refresh(row)
    return row


def push_invoice_to_buchhaltungsbutler(
    db: Session,
    *,
    document_id: UUID,
    path: str = "invoices/import",
    dry_run: bool = False,
) -> tuple[DocumentInvoice, dict[str, Any]]:
    row = get_invoice_by_document_id(db, document_id=document_id)
    if row is None:
        raise ValueError("Invoice metadata not found")
    doc = db.get(Document, document_id)
    if doc is None or doc.deleted_at is not None:
        raise ValueError("Document not found")
    if row.classification_status != "finalized":
        raise ValueError("invoice_not_finalized")

    payload = {
        "document_id": str(document_id),
        "invoice_nr": row.invoice_nr,
        "invoice_date": row.invoice_date.isoformat() if row.invoice_date else None,
        "value_euro": str(row.value_euro) if row.value_euro is not None else None,
        "value_net_euro": str(row.value_net_euro) if row.value_net_euro is not None else None,
        "value_vat_euro": str(row.value_vat_euro) if row.value_vat_euro is not None else None,
        "value_gross_euro": str(row.value_gross_euro) if row.value_gross_euro is not None else None,
        "tax_exchange": bool(row.tax_exchange),
        "sender_name": row.sender_name,
        "sender_company": row.sender_company,
        "sender_email": row.sender_email,
        "sender_type": row.sender_type,
        "sender_reference_id": row.sender_reference_id,
        "paid_status": row.paid_status,
        "file_name": doc.original_filename,
    }
    payload = {k: v for k, v in payload.items() if v not in (None, "")}

    row.bb_sync_status = "pushing"
    row.bb_last_error = None
    db.commit()

    if dry_run:
        row.bb_sync_status = "dry_run"
        row.bb_last_push_at = datetime.now(UTC)
        db.commit()
        db.refresh(row)
        return row, {"ok": True, "dry_run": True, "path": path, "payload": payload}

    client = BuchhaltungsButlerClient()
    try:
        response = client.request("POST", path, data=payload)
        row.bb_sync_status = "synced"
        row.bb_last_push_at = datetime.now(UTC)
        row.bb_last_error = None
        external_id = response.get("id") or response.get("external_id") or response.get("document_id")
        if external_id is not None:
            row.bb_external_id = str(external_id)
        db.commit()
        db.refresh(row)
        return row, response
    except BuchhaltungsButlerError as exc:
        row.bb_sync_status = "error"
        row.bb_last_push_at = datetime.now(UTC)
        row.bb_last_error = str(exc)[:2000]
        db.commit()
        db.refresh(row)
        raise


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
    row.sender_reference_id = defaults.get("sender_reference_id")
    row.invoice_type = defaults.get("invoice_type")
    row.paid_status = defaults.get("paid_status")
    row.classification_status = str(defaults.get("classification_status") or "not_finalized")
    row.classification_status_comment = defaults.get("classification_status_comment")
    row.classification_status_updated_at = datetime.now(UTC)
    row.invoice_nr = defaults.get("invoice_nr")
    row.value_euro = _safe_decimal(defaults.get("value_euro"))
    row.value_net_euro = _safe_decimal(defaults.get("value_net_euro"))
    row.value_vat_euro = _safe_decimal(defaults.get("value_vat_euro"))
    row.value_gross_euro = _safe_decimal(defaults.get("value_gross_euro"))
    if row.value_gross_euro is None and row.value_euro is not None:
        row.value_gross_euro = row.value_euro
    if row.value_euro is None and row.value_gross_euro is not None:
        row.value_euro = row.value_gross_euro
    row.tax_exchange = bool(defaults.get("tax_exchange")) if "tax_exchange" in defaults else bool(
        row.value_vat_euro in (None, Decimal("0"))
    )
    row.invoice_date = _safe_date(defaults.get("invoice_date"))
    if row.classification_status not in CLASSIFICATION_STATUSES:
        row.classification_status = "not_finalized"
    _validate_sender_reference(
        db,
        sender_type=row.sender_type,
        sender_reference_id=row.sender_reference_id,
    )
    _apply_finalized_propagation(db, row)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row
