"""Service helpers for invoice domain metadata linked to documents."""
from __future__ import annotations

import json
import hashlib
import re
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import String, and_, cast, or_, select
from sqlalchemy.orm import Session

from app.models.contractor import Contractor
from app.models.customer import Customer
from app.models.document import Document
from app.models.document import DocumentType
from app.models.document_invoice import DocumentInvoice
from app.models.mandant import Mandant
from app.models.supplier import Supplier
from app.services.buchhaltungsbutler import BuchhaltungsButlerClient, BuchhaltungsButlerError
from app.services.invoice_policy_engine import (
    evaluate_policy,
    remember_policy_feedback,
)
from app.schemas.invoice_policy import InvoiceInputContext, InvoiceProposalSet


INVOICE_DOCUMENT_CODES = {
    "subcontractor_invoice",
    "supplier_invoice",
    "mahnung",
}
SENDER_TYPES = {"subunternehmer", "lieferant", "kunde", "mandant"}
CLASSIFICATION_STATUSES = {"not_finalized", "finalized"}
STRICT_FINALIZE_REQUIRED_FIELDS = [
    "sender_street",
    "sender_hausnr",
    "sender_plz",
    "sender_city",
    "sender_country",
    "sender_email",
    "recipient_street",
    "recipient_hausnr",
    "recipient_plz",
    "recipient_city",
    "recipient_country",
    "invoice_nr",
    "invoice_date",
]


def _looks_like_uuid(value: str | None) -> bool:
    text = str(value or "").strip()
    return bool(text) and len(text) == 36


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


def _json_safe_dict(value: dict[str, Any] | None) -> dict[str, Any]:
    return _json_safe(dict(value or {}))


def _is_manual_field_patch(payload: dict[str, Any]) -> bool:
    if not payload.get("manual_override"):
        return False
    data_keys = {k for k in payload.keys() if not str(k).startswith("_") and k not in {"manual_override", "corrected_fields"}}
    return len(data_keys) == 1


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
        "mandant": Mandant,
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
        "mandant": "customer",
    }
    owner_kind = owner_kind_map.get(row.sender_type)
    if owner_kind is None:
        return
    doc.owner_kind = owner_kind
    doc.owner_id = UUID(row.sender_reference_id)


def _safe_decimal(value: Any) -> Decimal | None:
    from app.services.money_parse import parse_money_decimal

    return parse_money_decimal(value)


def _safe_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except Exception:
        pass
    dmy = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})", text)
    if not dmy:
        return None
    day = int(dmy.group(1))
    month = int(dmy.group(2))
    year = int(dmy.group(3))
    if year < 100:
        year = 2000 + year if year <= 69 else 1900 + year
    try:
        return date(year, month, day)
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
    sender_name = payload.get("sender_name") if "sender_name" in payload else row.sender_name
    sender_company = payload.get("sender_company") if "sender_company" in payload else row.sender_company
    if str(sender_company or "").strip() == "" and str(sender_name or "").strip() == "":
        errors["sender_company_or_sender_name"] = "required"
    recipient_name = payload.get("recipient_name") if "recipient_name" in payload else row.recipient_name
    recipient_company = payload.get("recipient_company") if "recipient_company" in payload else row.recipient_company
    if str(recipient_company or "").strip() == "" and str(recipient_name or "").strip() == "":
        errors["recipient_company_or_recipient_name"] = "required"
    gross_value = payload.get("value_gross_euro") if "value_gross_euro" in payload else row.value_gross_euro
    total_value = payload.get("value_euro") if "value_euro" in payload else row.value_euro
    if not _looks_numeric(gross_value) and not _looks_numeric(total_value):
        errors["value_gross_euro"] = "required_numeric_or_value_euro"

    net_value = payload.get("value_net_euro") if "value_net_euro" in payload else row.value_net_euro
    vat_value = payload.get("value_vat_euro") if "value_vat_euro" in payload else row.value_vat_euro
    vat_percent = payload.get("value_vat_percent") if "value_vat_percent" in payload else row.value_vat_percent
    if net_value not in (None, "") and not _looks_numeric(net_value):
        errors["value_net_euro"] = "invalid_numeric"
    if vat_value not in (None, "") and not _looks_numeric(vat_value):
        errors["value_vat_euro"] = "invalid_numeric"
    if vat_percent not in (None, "") and not _looks_numeric(vat_percent):
        errors["value_vat_percent"] = "invalid_numeric"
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
    sender_firstname: str | None = None,
    sender_lastname: str | None = None,
    mandant_id: UUID | None = None,
    invoice_month: str | None = None,
    invoice_type: str | None = None,
    paid_status: str | None = None,
    bb_sync_status: str | None = None,
    is_booked: bool | None = None,
    classification_status: str | None = None,
    sender_reference_id: str | None = None,
    limit: int = 200,
) -> list[DocumentInvoice]:
    stmt = select(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None)).order_by(DocumentInvoice.created_at.desc())
    if mandant_id:
        stmt = stmt.where(DocumentInvoice.mandant_id == mandant_id)
    if invoice_month:
        month_text = str(invoice_month).strip()
        if re.fullmatch(r"\d{4}-\d{2}", month_text):
            year, month = map(int, month_text.split("-"))
            start = date(year, month, 1)
            if month == 12:
                end = date(year + 1, 1, 1)
            else:
                end = date(year, month + 1, 1)
            stmt = stmt.where(
                DocumentInvoice.invoice_date.is_not(None),
                DocumentInvoice.invoice_date >= start,
                DocumentInvoice.invoice_date < end,
            )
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
    if sender_firstname or sender_lastname:
        stmt = stmt.outerjoin(
            Contractor,
            and_(
                DocumentInvoice.sender_type == "subunternehmer",
                DocumentInvoice.sender_reference_id == cast(Contractor.id, String),
                Contractor.deleted_at.is_(None),
            ),
        )
    if sender_firstname:
        needle = f"%{str(sender_firstname).strip()}%"
        stmt = stmt.where(
            or_(
                DocumentInvoice.sender_firstname.ilike(needle),
                Contractor.contractor_first_name.ilike(needle),
            )
        )
    if sender_lastname:
        needle = f"%{str(sender_lastname).strip()}%"
        stmt = stmt.where(
            or_(
                DocumentInvoice.sender_name.ilike(needle),
                Contractor.contractor_name.ilike(needle),
            )
        )
    stmt = stmt.limit(max(1, min(limit, 1000)))
    return db.execute(stmt).scalars().unique().all()


def get_invoice_by_document_id(db: Session, *, document_id: UUID) -> DocumentInvoice | None:
    return db.execute(
        select(DocumentInvoice).where(
            DocumentInvoice.document_id == document_id,
            DocumentInvoice.deleted_at.is_(None),
        )
    ).scalar_one_or_none()


def get_invoice_by_id(db: Session, *, invoice_id: UUID) -> DocumentInvoice | None:
    return db.execute(
        select(DocumentInvoice).where(
            DocumentInvoice.id == invoice_id,
            DocumentInvoice.deleted_at.is_(None),
        )
    ).scalar_one_or_none()


def soft_delete_invoice_by_id(
    db: Session,
    *,
    invoice_id: UUID,
    mode: str = "db_only",
) -> tuple[DocumentInvoice, dict[str, Any]]:
    from app.services.invoice_file_storage import delete_invoice

    normalized_mode = str(mode or "db_only").strip().lower()
    if normalized_mode not in {"db_only", "full"}:
        raise ValueError("Unsupported delete mode")
    return delete_invoice(db, invoice_id=invoice_id, mode=normalized_mode)


def _normalize_invoice_nr(value: str | None) -> str:
    return re.sub(r"\s+", "", str(value or "").strip().lower())


def find_invoice_duplicate_by_business_key(
    db: Session,
    *,
    sender_type: str | None,
    sender_reference_id: str | None,
    invoice_nr: str | None,
    invoice_date: Any,
    content_hash: str | None,
) -> DocumentInvoice | None:
    invoice_nr_norm = _normalize_invoice_nr(invoice_nr)
    invoice_date_val = _safe_date(invoice_date)
    if not invoice_nr_norm or invoice_date_val is None:
        return None
    content_hash_norm = str(content_hash or "").strip()
    stmt = select(DocumentInvoice).where(
        DocumentInvoice.deleted_at.is_(None),
        DocumentInvoice.invoice_date == invoice_date_val,
    )
    sender = str(sender_type or "").strip()
    sender_ref = str(sender_reference_id or "").strip()
    if sender:
        stmt = stmt.where(DocumentInvoice.sender_type == sender)
    if sender_ref:
        stmt = stmt.where(DocumentInvoice.sender_reference_id == sender_ref)
    rows = db.execute(stmt).scalars().all()
    for row in rows:
        if _normalize_invoice_nr(row.invoice_nr) != invoice_nr_norm:
            continue
        row_hash = str(row.content_hash or "").strip()
        if content_hash_norm and row_hash == content_hash_norm:
            return None
        return row
    return None


def get_invoice_by_content_hash(db: Session, *, content_hash: str) -> DocumentInvoice | None:
    token = str(content_hash or "").strip()
    if not token:
        return None
    return db.execute(
        select(DocumentInvoice).where(
            DocumentInvoice.content_hash == token,
            DocumentInvoice.deleted_at.is_(None),
        )
    ).scalar_one_or_none()


def enrich_invoice_from_commit_payload(
    db: Session,
    *,
    row: DocumentInvoice,
    payload: dict[str, Any],
    source_stage_item_id: UUID | None = None,
    source_email_id: UUID | None = None,
) -> DocumentInvoice:
    """Fill path/mail/mandant fields on an existing invoice row during stage commit."""
    file_path = str(payload.get("file_path") or "").strip()
    if file_path:
        row.file_path = file_path
    new_filename = str(payload.get("new_filename") or "").strip()
    if new_filename:
        row.new_filename = new_filename
    original_filename = str(payload.get("original_filename") or "").strip()
    if original_filename and not row.original_filename:
        row.original_filename = original_filename
    content_hash = str(payload.get("content_hash") or "").strip()
    if content_hash:
        row.content_hash = content_hash
    if payload.get("mime_type"):
        row.mime_type = str(payload.get("mime_type") or "").strip() or row.mime_type
    if payload.get("size_bytes") is not None:
        try:
            row.size_bytes = int(payload.get("size_bytes"))
        except Exception:
            pass
    if payload.get("storage_data_table"):
        row.storage_data_table = str(payload.get("storage_data_table") or row.storage_data_table or "documents_invoices")
    if source_stage_item_id is not None:
        row.source_stage_item_id = source_stage_item_id
    if source_email_id is not None:
        row.source_email_id = source_email_id
    if payload.get("mailbox") is not None:
        row.mailbox = str(payload.get("mailbox") or "").strip() or None
    if payload.get("message_id_o365") is not None:
        row.message_id_o365 = str(payload.get("message_id_o365") or "").strip() or None
    if payload.get("currency") is not None:
        row.currency = str(payload.get("currency") or "EUR").strip().upper()[:3] or "EUR"
    for uuid_field in ("mandant_id", "mandant_contact_id"):
        raw = payload.get(uuid_field)
        if raw in (None, ""):
            continue
        try:
            setattr(row, uuid_field, UUID(str(raw)))
        except Exception:
            continue
    if row.document_id and (not row.file_path or not row.new_filename or not row.content_hash):
        doc = db.get(Document, row.document_id)
        if doc and doc.deleted_at is None:
            if not row.file_path and doc.file_path:
                row.file_path = str(doc.file_path)
            if not row.new_filename:
                row.new_filename = str(doc.new_filename or Path(str(doc.file_path or "")).name or "").strip() or None
            if not row.original_filename and doc.original_filename:
                row.original_filename = doc.original_filename
            if not row.content_hash and doc.content_hash:
                row.content_hash = doc.content_hash
    db.flush()
    return row


def upsert_invoice_by_storage_payload(
    db: Session,
    *,
    payload: dict[str, Any],
    source_stage_item_id: UUID | None = None,
    source_email_id: UUID | None = None,
) -> DocumentInvoice:
    content_hash = str(payload.get("content_hash") or "").strip()
    if not content_hash:
        raise ValueError("content_hash_required")
    row = get_invoice_by_content_hash(db, content_hash=content_hash)
    if row is None:
        row = DocumentInvoice(
            content_hash=content_hash,
            storage_data_table=str(payload.get("storage_data_table") or "documents_invoices"),
        )
        db.add(row)
        db.flush()
    row.storage_data_table = str(payload.get("storage_data_table") or row.storage_data_table or "documents_invoices")
    row.file_path = str(payload.get("file_path") or row.file_path or "").strip() or row.file_path
    row.original_filename = str(payload.get("original_filename") or row.original_filename or "").strip() or row.original_filename
    row.new_filename = str(payload.get("new_filename") or row.new_filename or "").strip() or row.new_filename
    row.mime_type = str(payload.get("mime_type") or row.mime_type or "").strip() or row.mime_type
    if payload.get("size_bytes") is not None:
        try:
            row.size_bytes = int(payload.get("size_bytes"))
        except Exception:
            pass
    if source_stage_item_id is not None:
        row.source_stage_item_id = source_stage_item_id
    if source_email_id is not None:
        row.source_email_id = source_email_id
    if payload.get("mailbox") is not None:
        row.mailbox = str(payload.get("mailbox") or "").strip() or None
    if payload.get("message_id_o365") is not None:
        row.message_id_o365 = str(payload.get("message_id_o365") or "").strip() or None
    if "sender_type" in payload:
        row.sender_type = str(payload.get("sender_type") or "").strip() or None
    if "sender_reference_id" in payload:
        row.sender_reference_id = str(payload.get("sender_reference_id") or "").strip() or None
    for uuid_field in ("mandant_id", "mandant_contact_id"):
        if uuid_field in payload:
            raw = payload.get(uuid_field)
            if raw in (None, ""):
                setattr(row, uuid_field, None)
            else:
                try:
                    setattr(row, uuid_field, UUID(str(raw)))
                except Exception as exc:
                    raise ValueError(f"{uuid_field}_must_be_uuid") from exc
    for key in (
        "invoice_type",
        "paid_status",
        "classification_status",
        "classification_status_comment",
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
        "tax_id",
        "invoices_text_original",
        "invoice_text_german",
        "policy_decision_version",
        "notes",
        "source_file_path",
        "source_original_filename",
        "source_mime_type",
        "currency",
    ):
        if key in payload:
            if key == "currency":
                row.currency = str(payload.get(key) or "EUR").strip().upper()[:3] or "EUR"
            else:
                setattr(row, key, payload.get(key))
    if "invoice_date" in payload:
        row.invoice_date = _safe_date(payload.get("invoice_date"))
    if "tax_id" in payload:
        row.tax_id = str(payload.get("tax_id") or "").strip()[:64] or None
    if "value_euro" in payload:
        row.value_euro = _safe_decimal(payload.get("value_euro"))
    if "value_net_euro" in payload:
        row.value_net_euro = _safe_decimal(payload.get("value_net_euro"))
    if "value_vat_euro" in payload:
        row.value_vat_euro = _safe_decimal(payload.get("value_vat_euro"))
    if "value_vat_percent" in payload:
        row.value_vat_percent = _safe_decimal(payload.get("value_vat_percent"))
    if "value_gross_euro" in payload:
        row.value_gross_euro = _safe_decimal(payload.get("value_gross_euro"))
    if "currency" in payload:
        row.currency = str(payload.get("currency") or "EUR").strip().upper()[:3] or "EUR"
    row.tax_exchange = bool(payload.get("tax_exchange", row.tax_exchange))
    if row.value_euro is None and row.value_gross_euro is not None:
        row.value_euro = row.value_gross_euro
    policy_contract = evaluate_policy(
        context=InvoiceInputContext(
            document_id=str(row.document_id) if row.document_id else None,
            stage_item_id=str(source_stage_item_id) if source_stage_item_id else None,
            sender_email=row.sender_email,
            text_original=row.invoices_text_original,
            text_german=row.invoice_text_german,
        ),
        proposals=InvoiceProposalSet(
            deterministic={
                "invoice_nr": row.invoice_nr,
                "invoice_date": row.invoice_date.isoformat() if row.invoice_date else None,
                "value_euro": row.value_euro,
                "value_net_euro": row.value_net_euro,
                "value_vat_euro": row.value_vat_euro,
                "value_vat_percent": row.value_vat_percent,
                "value_gross_euro": row.value_gross_euro,
                "tax_exchange": row.tax_exchange,
                "sender_company": row.sender_company,
                "recipient_company": row.recipient_company,
                "recipient_name": row.recipient_name,
                "recipient_firstname": row.recipient_firstname,
            },
            learned={},
            llm={},
            typed_llm={},
        ),
    )
    final_fields = dict(policy_contract.final_fields or {})
    if "invoice_nr" in final_fields:
        row.invoice_nr = final_fields.get("invoice_nr")
    if "value_euro" in final_fields:
        row.value_euro = _safe_decimal(final_fields.get("value_euro"))
    if "value_net_euro" in final_fields:
        row.value_net_euro = _safe_decimal(final_fields.get("value_net_euro"))
    if "value_vat_euro" in final_fields:
        row.value_vat_euro = _safe_decimal(final_fields.get("value_vat_euro"))
    if "value_vat_percent" in final_fields:
        row.value_vat_percent = _safe_decimal(final_fields.get("value_vat_percent"))
    if "value_gross_euro" in final_fields:
        row.value_gross_euro = _safe_decimal(final_fields.get("value_gross_euro"))
    if "tax_exchange" in final_fields:
        row.tax_exchange = bool(final_fields.get("tax_exchange"))
    row.policy_contract = json.loads(json.dumps(policy_contract.model_dump(), ensure_ascii=False, default=str))
    row.policy_decision_version = policy_contract.policy_version
    db.flush()
    return row


def _parse_invoice_date_from_text(text: str | None) -> tuple[date | None, dict[str, Any]]:
    from app.services.matchers.invoice_bool import extract_invoice_date_with_evidence

    evidence = extract_invoice_date_with_evidence(text)
    value = evidence.get("value")
    parsed = _safe_date(value) if value else None
    candidate_values: list[str] = []
    for item in evidence.get("candidates") or []:
        if isinstance(item, dict):
            candidate = item.get("value")
            if candidate:
                candidate_values.append(str(candidate))
        elif item:
            candidate_values.append(str(item))
    return parsed, {
        "reason_code": evidence.get("reason_code") or "invoice_date_not_found",
        "ambiguous": bool(evidence.get("ambiguous")),
        "candidates": candidate_values[:8],
    }


def hydrate_invoice_missing_fields(
    db: Session,
    *,
    document_id: UUID,
) -> tuple[DocumentInvoice, dict[str, Any]]:
    row = get_invoice_by_document_id(db, document_id=document_id)
    if row is None:
        raise ValueError("Invoice metadata not found")
    doc = db.get(Document, document_id)
    if doc is None or doc.deleted_at is not None:
        raise ValueError("Document not found")

    payload: dict[str, Any] = {"_fill_only_missing": True}
    changed_fields: list[str] = []

    date_meta: dict[str, Any] = {"reason_code": "invoice_date_already_present", "ambiguous": False, "candidates": []}
    if row.invoice_date is None:
        text_candidates = [
            row.invoice_text_german,
            row.invoices_text_original,
            doc.translation_text_de,
            doc.ocr_text,
        ]
        parsed_date: date | None = None
        for candidate in text_candidates:
            parsed_date, date_meta = _parse_invoice_date_from_text(candidate)
            if parsed_date:
                break
        if parsed_date:
            payload["invoice_date"] = parsed_date.isoformat()
            changed_fields.append("invoice_date")

    if len(payload) == 1:
        return row, {"changed_fields": [], "status": "no_missing_fields_filled", "invoice_date_meta": date_meta}

    # Backfill path must stay minimal and deterministic: only set invoice_date
    # without re-running the full policy write pipeline.
    row.invoice_date = _safe_date(payload.get("invoice_date"))
    db.commit()
    db.refresh(row)
    return row, {"changed_fields": changed_fields, "status": "updated", "invoice_date_meta": date_meta}


def hydrate_missing_invoices(
    db: Session,
    *,
    limit: int = 100,
) -> dict[str, Any]:
    rows = db.execute(
        select(DocumentInvoice)
        .where(
            DocumentInvoice.deleted_at.is_(None),
            DocumentInvoice.invoice_date.is_(None),
        )
        .order_by(DocumentInvoice.created_at.desc())
        .limit(max(1, min(limit, 1000)))
    ).scalars().all()
    processed = 0
    updated = 0
    skipped = 0
    ambiguous = 0
    details: list[dict[str, Any]] = []
    for row in rows:
        processed += 1
        try:
            refreshed, meta = hydrate_invoice_missing_fields(db, document_id=row.document_id)
            if meta.get("changed_fields"):
                updated += 1
            else:
                skipped += 1
            date_meta = dict(meta.get("invoice_date_meta") or {})
            if bool(date_meta.get("ambiguous")):
                ambiguous += 1
            details.append(
                {
                    "document_id": str(refreshed.document_id),
                    "changed_fields": list(meta.get("changed_fields") or []),
                    "status": meta.get("status"),
                    "invoice_date_reason_code": date_meta.get("reason_code"),
                    "invoice_date_ambiguous": bool(date_meta.get("ambiguous")),
                }
            )
        except ValueError as exc:
            details.append({"document_id": str(row.document_id), "status": str(exc), "changed_fields": []})
    return {
        "processed": processed,
        "updated": updated,
        "skipped": skipped,
        "ambiguous": ambiguous,
        "items": details,
    }


def invoice_storage_consistency(
    db: Session,
    *,
    invoices_root: Path,
    legacy_root: Path,
    sample_limit: int = 200,
    verify_hash: bool = False,
) -> dict[str, Any]:
    from app.services.invoice_file_storage import invoice_storage_consistency_extended

    return invoice_storage_consistency_extended(
        db,
        invoices_root=invoices_root,
        legacy_root=legacy_root,
        sample_limit=sample_limit,
        verify_hash=verify_hash,
    )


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
    previous_values: dict[str, Any] = {}
    if row is None:
        row = DocumentInvoice(document_id=document_id)
        db.add(row)
        db.flush()
    else:
        previous_values = {
            "invoice_nr": row.invoice_nr,
            "sender_company": row.sender_company,
            "recipient_company": row.recipient_company,
            "recipient_name": row.recipient_name,
            "recipient_firstname": row.recipient_firstname,
            "value_euro": str(row.value_euro) if row.value_euro is not None else None,
            "value_net_euro": str(row.value_net_euro) if row.value_net_euro is not None else None,
            "value_vat_euro": str(row.value_vat_euro) if row.value_vat_euro is not None else None,
            "value_vat_percent": str(row.value_vat_percent) if row.value_vat_percent is not None else None,
            "value_gross_euro": str(row.value_gross_euro) if row.value_gross_euro is not None else None,
            "tax_exchange": bool(row.tax_exchange),
        }

    fill_only_missing = bool(payload.get("_fill_only_missing", False))

    for field in (
        "sender_type",
        "sender_reference_id",
        "mandant_id",
        "mandant_contact_id",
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
        "tax_id",
        "invoices_text_original",
        "invoice_text_german",
        "policy_decision_version",
        "currency",
    ):
        _set_if_present(row, payload, field, fill_only_missing=fill_only_missing)
    for uuid_field in ("mandant_id", "mandant_contact_id"):
        if uuid_field in payload and (not fill_only_missing or getattr(row, uuid_field) in (None, "")):
            raw = payload.get(uuid_field)
            if raw in (None, ""):
                setattr(row, uuid_field, None)
            else:
                try:
                    setattr(row, uuid_field, UUID(str(raw)))
                except Exception as exc:
                    raise ValueError(f"{uuid_field}_must_be_uuid") from exc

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
    if "value_vat_percent" in payload:
        if not fill_only_missing or row.value_vat_percent is None:
            row.value_vat_percent = _safe_decimal(payload.get("value_vat_percent"))
    if "value_gross_euro" in payload:
        if not fill_only_missing or row.value_gross_euro is None:
            row.value_gross_euro = _safe_decimal(payload.get("value_gross_euro"))
    if "currency" in payload:
        if not fill_only_missing or not str(row.currency or "").strip():
            row.currency = str(payload.get("currency") or "EUR").strip().upper()[:3] or "EUR"
    # Legacy compatibility: keep value_euro as canonical total amount.
    if row.value_euro is None and row.value_gross_euro is not None:
        row.value_euro = row.value_gross_euro
    row.tax_exchange = _derive_tax_exchange(payload=payload, row=row)
    total_base = row.value_euro if row.value_euro is not None else row.value_gross_euro
    if row.value_net_euro is None and total_base is not None and (
        row.tax_exchange or row.value_vat_euro in (None, Decimal("0"))
    ):
        row.value_net_euro = total_base
        if row.value_vat_euro is None:
            row.value_vat_euro = Decimal("0")
    if "invoice_date" in payload:
        if not fill_only_missing or row.invoice_date is None:
            row.invoice_date = _safe_date(payload.get("invoice_date"))
    if "tax_id" in payload:
        if not fill_only_missing or row.tax_id in (None, ""):
            row.tax_id = str(payload.get("tax_id") or "").strip()[:64] or None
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

    # Deterministic policy contract: all invoice writes are normalized by policy.
    policy_contract = evaluate_policy(
        context=InvoiceInputContext(
            document_id=str(document_id),
            stage_item_id=str(source_stage_item_id) if source_stage_item_id else None,
            sender_email=payload.get("sender_email") or row.sender_email,
            text_original=payload.get("invoices_text_original") or row.invoices_text_original,
            text_german=payload.get("invoice_text_german") or row.invoice_text_german,
        ),
        proposals=InvoiceProposalSet(
            deterministic={
                "invoice_nr": payload.get("invoice_nr", row.invoice_nr),
                "invoice_date": payload.get("invoice_date", row.invoice_date.isoformat() if row.invoice_date else None),
                "value_euro": payload.get("value_euro", row.value_euro),
                "value_net_euro": payload.get("value_net_euro", row.value_net_euro),
                "value_vat_euro": payload.get("value_vat_euro", row.value_vat_euro),
                "value_vat_percent": payload.get("value_vat_percent", row.value_vat_percent),
                "value_gross_euro": payload.get("value_gross_euro", row.value_gross_euro),
                "tax_exchange": payload.get("tax_exchange", row.tax_exchange),
                "sender_company": payload.get("sender_company", row.sender_company),
                "recipient_company": payload.get("recipient_company", row.recipient_company),
                "recipient_name": payload.get("recipient_name", row.recipient_name),
                "recipient_firstname": payload.get("recipient_firstname", row.recipient_firstname),
            },
            learned={},
            llm={},
            typed_llm={},
        ),
    )
    final_fields = dict(policy_contract.final_fields or {})
    manual_override = bool(payload.get("manual_override"))
    manual_field_patch = _is_manual_field_patch(payload)
    for text_field in ("invoices_text_original", "invoice_text_german"):
        candidate = payload.get(text_field) if text_field in payload else getattr(row, text_field, None)
        if candidate not in (None, ""):
            setattr(row, text_field, str(candidate))
    if not manual_field_patch:
        for key in (
            "invoice_nr",
            "sender_company",
            "recipient_company",
            "recipient_name",
            "recipient_firstname",
        ):
            if key in final_fields:
                setattr(row, key, final_fields.get(key))
        if "value_euro" in final_fields:
            row.value_euro = _safe_decimal(final_fields.get("value_euro"))
        if "value_net_euro" in final_fields:
            row.value_net_euro = _safe_decimal(final_fields.get("value_net_euro"))
        if "value_vat_euro" in final_fields:
            row.value_vat_euro = _safe_decimal(final_fields.get("value_vat_euro"))
        if "value_vat_percent" in final_fields:
            row.value_vat_percent = _safe_decimal(final_fields.get("value_vat_percent"))
        if "value_gross_euro" in final_fields:
            row.value_gross_euro = _safe_decimal(final_fields.get("value_gross_euro"))
        if "tax_exchange" in final_fields:
            row.tax_exchange = bool(final_fields.get("tax_exchange"))
    row.policy_contract = _json_safe(policy_contract.model_dump())
    row.policy_decision_version = policy_contract.policy_version

    status_in_payload = "classification_status" in payload
    if row.classification_status == "finalized" or (status_in_payload and str(payload.get("classification_status") or "") == "finalized"):
        field_errors = _validate_invoice_fields_for_finalize(payload, row)
        if field_errors:
            raise ValueError(f"invoice_validation_error::{json.dumps(field_errors)}")
    _validate_sender_reference(
        db,
        sender_type=row.sender_type,
        sender_reference_id=row.sender_reference_id,
    )
    _apply_finalized_propagation(db, row)
    doc = db.get(Document, document_id)
    if doc and doc.deleted_at is None:
        if not row.file_path and doc.file_path:
            row.file_path = str(doc.file_path)
        if not row.new_filename:
            row.new_filename = str(doc.new_filename or Path(str(doc.file_path or "")).name or "").strip() or None
        if not row.original_filename and doc.original_filename:
            row.original_filename = doc.original_filename
        if not row.content_hash and doc.content_hash:
            row.content_hash = doc.content_hash
        if not row.mime_type and doc.mime_type:
            row.mime_type = doc.mime_type
        if row.size_bytes is None and doc.size_bytes is not None:
            row.size_bytes = doc.size_bytes
    if source_stage_item_id is not None:
        row.source_stage_item_id = source_stage_item_id
    if payload.get("notes") is not None:
        row.notes = str(payload["notes"])

    corrected_fields = dict(payload.get("corrected_fields") or {})
    if previous_values:
        for key, old_value in previous_values.items():
            if key not in final_fields:
                continue
            new_value = final_fields.get(key)
            if str(old_value or "") != str(new_value or ""):
                corrected_fields[key] = {"old": old_value, "new": new_value}

    remember_policy_feedback(
        db,
        sender_type=row.sender_type,
        sender_reference_id=row.sender_reference_id,
        sender_email=row.sender_email,
        text_original=row.invoices_text_original,
        accepted_fields=_json_safe_dict(policy_contract.accepted_fields or {}),
        corrected_fields=_json_safe_dict(corrected_fields),
        source_kind="manual_corrected" if manual_override else "auto_finalized",
    )

    db.commit()
    db.refresh(row)
    return row


def upsert_invoice_by_id(
    db: Session,
    *,
    invoice_id: UUID,
    payload: dict[str, Any],
) -> DocumentInvoice:
    row = get_invoice_by_id(db, invoice_id=invoice_id)
    if row is None:
        raise ValueError("Invoice metadata not found")
    can_use_document_path = False
    if row.document_id:
        doc = db.get(Document, row.document_id)
        if doc is not None and doc.deleted_at is None:
            doc_type = db.execute(
                select(DocumentType).where(DocumentType.id == doc.document_type_id)
            ).scalar_one_or_none()
            if doc_type is not None and doc_type.code in INVOICE_DOCUMENT_CODES:
                can_use_document_path = True
    if can_use_document_path:
        return upsert_invoice_by_document_id(
            db,
            document_id=row.document_id,
            payload=payload,
        )
    fill_only_missing = bool(payload.get("_fill_only_missing", False))
    for field in (
        "sender_type",
        "sender_reference_id",
        "mandant_id",
        "mandant_contact_id",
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
        "tax_id",
        "invoices_text_original",
        "invoice_text_german",
        "policy_decision_version",
    ):
        _set_if_present(row, payload, field, fill_only_missing=fill_only_missing)
    if "value_euro" in payload and (not fill_only_missing or row.value_euro is None):
        row.value_euro = _safe_decimal(payload.get("value_euro"))
    if "value_net_euro" in payload and (not fill_only_missing or row.value_net_euro is None):
        row.value_net_euro = _safe_decimal(payload.get("value_net_euro"))
    if "value_vat_euro" in payload and (not fill_only_missing or row.value_vat_euro is None):
        row.value_vat_euro = _safe_decimal(payload.get("value_vat_euro"))
    if "value_vat_percent" in payload and (not fill_only_missing or row.value_vat_percent is None):
        row.value_vat_percent = _safe_decimal(payload.get("value_vat_percent"))
    if "value_gross_euro" in payload and (not fill_only_missing or row.value_gross_euro is None):
        row.value_gross_euro = _safe_decimal(payload.get("value_gross_euro"))
    if row.value_euro is None and row.value_gross_euro is not None:
        row.value_euro = row.value_gross_euro
    row.tax_exchange = _derive_tax_exchange(payload=payload, row=row)
    if "invoice_date" in payload and (not fill_only_missing or row.invoice_date is None):
        row.invoice_date = _safe_date(payload.get("invoice_date"))
    if payload.get("notes") is not None:
        row.notes = str(payload["notes"])
    if row.classification_status == "finalized" or (
        "classification_status" in payload and str(payload.get("classification_status") or "") == "finalized"
    ):
        field_errors = _validate_invoice_fields_for_finalize(payload, row)
        if field_errors:
            raise ValueError(f"invoice_validation_error::{json.dumps(field_errors)}")
    _validate_sender_reference(
        db,
        sender_type=row.sender_type,
        sender_reference_id=row.sender_reference_id,
    )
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
    if (doc is None or doc.deleted_at is not None) and row.file_path:
        doc = None
    elif doc is None or doc.deleted_at is not None:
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
        "value_vat_percent": str(row.value_vat_percent) if row.value_vat_percent is not None else None,
        "value_gross_euro": str(row.value_gross_euro) if row.value_gross_euro is not None else None,
        "tax_exchange": bool(row.tax_exchange),
        "sender_name": row.sender_name,
        "sender_company": row.sender_company,
        "sender_email": row.sender_email,
        "sender_type": row.sender_type,
        "sender_reference_id": row.sender_reference_id,
        "paid_status": row.paid_status,
        "file_name": row.original_filename or (doc.original_filename if doc else None),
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
    row.value_vat_percent = _safe_decimal(defaults.get("value_vat_percent"))
    row.value_gross_euro = _safe_decimal(defaults.get("value_gross_euro"))
    row.currency = str(defaults.get("currency") or "EUR").strip().upper()[:3] or "EUR"
    row.invoices_text_original = str(defaults.get("invoices_text_original") or "").strip() or None
    row.invoice_text_german = str(defaults.get("invoice_text_german") or "").strip() or None
    row.policy_decision_version = str(defaults.get("policy_decision_version") or "").strip() or None
    if row.value_euro is None and row.value_gross_euro is not None:
        row.value_euro = row.value_gross_euro
    row.tax_exchange = bool(defaults.get("tax_exchange")) if "tax_exchange" in defaults else bool(
        row.value_vat_euro in (None, Decimal("0"))
    )
    total_base = row.value_euro if row.value_euro is not None else row.value_gross_euro
    if row.value_net_euro is None and total_base is not None and (
        row.tax_exchange or row.value_vat_euro in (None, Decimal("0"))
    ):
        row.value_net_euro = total_base
        if row.value_vat_euro is None:
            row.value_vat_euro = Decimal("0")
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
