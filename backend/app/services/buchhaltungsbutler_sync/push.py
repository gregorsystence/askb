"""Push invoice PDF + metadata to BB receipts/upload."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.models.document_invoice import DocumentInvoice
from app.services.buchhaltungsbutler import BuchhaltungsButlerClient
from app.services.invoice_file_storage import resolve_invoice_file


def _format_amount(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return f"{value:.2f}"


def _format_date(value: date | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()


def build_upload_payload(row: DocumentInvoice) -> dict[str, str]:
    counterparty = (row.sender_company or row.sender_name or "").strip()
    amount = row.value_gross_euro if row.value_gross_euro is not None else row.value_euro
    payload = {
        "type": "invoice inbound",
        "counterparty": counterparty,
        "invoicenumber": str(row.invoice_nr or "").strip(),
        "amount": _format_amount(amount) or "",
        "date": _format_date(row.invoice_date) or "",
    }
    return {k: v for k, v in payload.items() if v}


def resolve_upload_file(db: Session, row: DocumentInvoice) -> tuple[Path, str, bytes]:
    resolved = resolve_invoice_file(db, row)
    if not resolved.path or not resolved.exists:
        raise ValueError("invoice_pdf_missing")
    file_bytes = resolved.path.read_bytes()
    file_name = row.original_filename or resolved.path.name
    return resolved.path, file_name, file_bytes


def upload_invoice_to_bb(
    db: Session,
    *,
    row: DocumentInvoice,
    client: BuchhaltungsButlerClient,
    dry_run: bool = True,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    fields = build_upload_payload(row)
    file_path, file_name, file_bytes = resolve_upload_file(db, row)
    request_summary = {
        "endpoint": "receipts/upload",
        "params": fields,
        "file_path": str(file_path),
        "file_name": file_name,
        "size_bytes": len(file_bytes),
    }
    if dry_run:
        return request_summary, None
    response = client.upload_receipt(
        "receipts/upload",
        fields=fields,
        file_name=file_name,
        file_bytes=file_bytes,
    )
    return request_summary, response
