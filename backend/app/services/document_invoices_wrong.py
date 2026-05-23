"""Service helpers for wrong/superseded invoice rows."""
from __future__ import annotations

import json
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.document_invoice import DocumentInvoice
from app.models.document_invoice_wrong import DocumentInvoiceWrong
from app.services import document_invoices

settings = get_settings()


def _normalize_invoice_nr(value: str | None) -> str:
    return document_invoices._normalize_invoice_nr(value)


def _parse_notes(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _dump_notes(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def wrong_invoice_root() -> Path:
    root = Path(settings.documents_storage_root).parent / "rechnungseingang" / "wrong"
    root.mkdir(parents=True, exist_ok=True)
    return root


def wrong_invoice_path(*, base_name: str) -> Path:
    root = wrong_invoice_root()
    target = root / base_name
    if not target.exists():
        return target
    stem = target.stem
    suffix = target.suffix
    idx = 1
    while True:
        candidate = root / f"{stem}_{idx:02d}{suffix}"
        if not candidate.exists():
            return candidate
        idx += 1


def list_wrong_invoice_rows(
    db: Session,
    *,
    sender_type: str | None = None,
    sender_reference_id: str | None = None,
    invoice_correct: bool | None = None,
    limit: int = 200,
) -> list[DocumentInvoiceWrong]:
    stmt = (
        select(DocumentInvoiceWrong)
        .where(DocumentInvoiceWrong.deleted_at.is_(None))
        .order_by(DocumentInvoiceWrong.created_at.desc())
    )
    if sender_type:
        stmt = stmt.where(DocumentInvoiceWrong.sender_type == sender_type)
    if sender_reference_id:
        stmt = stmt.where(DocumentInvoiceWrong.sender_reference_id == sender_reference_id)
    if invoice_correct is not None:
        stmt = stmt.where(DocumentInvoiceWrong.invoice_correct == bool(invoice_correct))
    stmt = stmt.limit(max(1, min(limit, 1000)))
    return db.execute(stmt).scalars().all()


def get_wrong_by_content_hash(db: Session, *, content_hash: str) -> DocumentInvoiceWrong | None:
    token = str(content_hash or "").strip()
    if not token:
        return None
    return db.execute(
        select(DocumentInvoiceWrong).where(
            DocumentInvoiceWrong.content_hash == token,
            DocumentInvoiceWrong.deleted_at.is_(None),
        )
    ).scalar_one_or_none()


def find_by_group_key(
    db: Session,
    *,
    sender_type: str | None,
    sender_reference_id: str | None,
    invoice_nr: str | None,
) -> list[DocumentInvoiceWrong]:
    invoice_nr_norm = _normalize_invoice_nr(invoice_nr)
    if not invoice_nr_norm or not sender_reference_id:
        return []
    stmt = select(DocumentInvoiceWrong).where(
        DocumentInvoiceWrong.deleted_at.is_(None),
        DocumentInvoiceWrong.sender_reference_id == str(sender_reference_id).strip(),
    )
    sender = str(sender_type or "").strip()
    if sender:
        stmt = stmt.where(DocumentInvoiceWrong.sender_type == sender)
    rows = db.execute(stmt).scalars().all()
    return [row for row in rows if _normalize_invoice_nr(row.invoice_nr) == invoice_nr_norm]


def upsert_wrong_by_storage_payload(
    db: Session,
    *,
    payload: dict[str, Any],
    source_stage_item_id: UUID | None = None,
    source_email_id: UUID | None = None,
) -> DocumentInvoiceWrong:
    content_hash = str(payload.get("content_hash") or "").strip()
    if not content_hash:
        raise ValueError("content_hash_required")
    row = get_wrong_by_content_hash(db, content_hash=content_hash)
    if row is None:
        row = DocumentInvoiceWrong(
            content_hash=content_hash,
            storage_data_table="documents_invoices_wrong",
            invoice_correct=False,
        )
        db.add(row)
        db.flush()
    _apply_payload(row, payload, source_stage_item_id=source_stage_item_id, source_email_id=source_email_id)
    db.flush()
    return row


def _apply_payload(
    row: DocumentInvoiceWrong,
    payload: dict[str, Any],
    *,
    source_stage_item_id: UUID | None,
    source_email_id: UUID | None,
) -> None:
    for key in (
        "file_path",
        "original_filename",
        "new_filename",
        "mime_type",
        "sender_type",
        "sender_reference_id",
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
        "mailbox",
        "message_id_o365",
        "invoice_correct_reason",
        "invoice_correct_source",
    ):
        if key in payload:
            setattr(row, key, payload.get(key))
    if "invoice_date" in payload:
        row.invoice_date = document_invoices._safe_date(payload.get("invoice_date"))
    for amount_key in ("value_net_euro", "value_vat_euro", "value_vat_percent", "value_gross_euro"):
        if amount_key in payload:
            setattr(row, amount_key, document_invoices._safe_decimal(payload.get(amount_key)))
    if "currency" in payload:
        row.currency = str(payload.get("currency") or "EUR").strip().upper()[:3] or "EUR"
    if "tax_exchange" in payload:
        row.tax_exchange = bool(payload.get("tax_exchange"))
    if "invoice_correct" in payload:
        row.invoice_correct = bool(payload.get("invoice_correct"))
    else:
        row.invoice_correct = False
    if payload.get("invoice_correct_reason") or payload.get("invoice_correct_source"):
        row.invoice_correct_updated_at = datetime.now(UTC)
    if source_stage_item_id is not None:
        row.source_stage_item_id = source_stage_item_id
    if source_email_id is not None:
        row.source_email_id = source_email_id
    for uuid_field in ("mandant_id", "mandant_contact_id"):
        if uuid_field in payload:
            raw = payload.get(uuid_field)
            if raw in (None, ""):
                setattr(row, uuid_field, None)
            else:
                setattr(row, uuid_field, UUID(str(raw)))
    if payload.get("size_bytes") is not None:
        try:
            row.size_bytes = int(payload.get("size_bytes"))
        except Exception:
            pass


def move_invoice_to_wrong(
    db: Session,
    *,
    invoice_row: DocumentInvoice,
    reason: str = "duplicate_superseded",
    source: str = "auto_duplicate",
    superseded_by_invoice_id: UUID | None = None,
    allow_if_booked: bool = False,
) -> DocumentInvoiceWrong | None:
    if invoice_row.deleted_at is not None:
        return None
    if (invoice_row.is_booked or invoice_row.bb_present) and not allow_if_booked:
        invoice_row.invoice_correct = False
        invoice_row.invoice_correct_reason = reason
        invoice_row.invoice_correct_source = source
        invoice_row.invoice_correct_updated_at = datetime.now(UTC)
        notes = _parse_notes(invoice_row.notes)
        notes["move_to_wrong_blocked"] = {"reason": reason, "booked": invoice_row.is_booked, "bb_present": invoice_row.bb_present}
        invoice_row.notes = _dump_notes(notes)
        db.flush()
        return None

    payload: dict[str, Any] = {}
    for col in DocumentInvoice.__table__.columns:
        name = col.name
        if name in {"id", "created_at", "updated_at", "deleted_at", "storage_data_table"}:
            continue
        payload[name] = getattr(invoice_row, name)

    notes = _parse_notes(invoice_row.notes)
    notes["superseded_from_invoice_id"] = str(invoice_row.id)
    if superseded_by_invoice_id:
        notes["superseded_by_invoice_id"] = str(superseded_by_invoice_id)
        notes["superseded_at"] = datetime.now(UTC).isoformat()
    payload["notes"] = _dump_notes(notes)
    payload["invoice_correct"] = False
    payload["invoice_correct_reason"] = reason
    payload["invoice_correct_source"] = source

    file_path = str(invoice_row.file_path or "").strip()
    if file_path:
        src = Path(file_path)
        if src.exists():
            dest = wrong_invoice_path(base_name=src.name)
            shutil.move(str(src), str(dest))
            payload["file_path"] = str(dest)
            payload["new_filename"] = dest.name

    wrong_row = upsert_wrong_by_storage_payload(
        db,
        payload=payload,
        source_stage_item_id=invoice_row.source_stage_item_id,
        source_email_id=invoice_row.source_email_id,
    )
    invoice_row.deleted_at = datetime.now(UTC)
    db.flush()
    return wrong_row


def set_invoice_correctness(
    db: Session,
    *,
    row: DocumentInvoice,
    invoice_correct: bool,
    reason: str | None = None,
    source: str | None = None,
    evidence: dict[str, Any] | None = None,
) -> DocumentInvoice:
    row.invoice_correct = bool(invoice_correct)
    row.invoice_correct_reason = reason
    row.invoice_correct_source = source
    row.invoice_correct_updated_at = datetime.now(UTC)
    if evidence:
        notes = _parse_notes(row.notes)
        notes["invoice_correct_evidence"] = evidence
        row.notes = _dump_notes(notes)
    db.flush()
    return row
