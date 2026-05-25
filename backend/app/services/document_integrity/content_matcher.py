"""Business-key matching for committed documents."""
from __future__ import annotations

import hashlib
from typing import Any

from app.services import document_invoices


def build_hash_group_key(content_hash: str) -> str:
    token = str(content_hash or "").strip()
    return f"hash:{token}" if token else ""


def build_invoice_business_key(
    *,
    sender_type: str | None,
    sender_reference_id: str | None,
    invoice_nr: str | None,
    invoice_date: Any,
) -> str | None:
    nr = document_invoices._normalize_invoice_nr(invoice_nr)
    date_val = document_invoices._safe_date(invoice_date)
    ref = str(sender_reference_id or "").strip()
    if not nr or date_val is None or not ref:
        return None
    sender = str(sender_type or "").strip()
    raw = f"invoice|{sender}|{ref}|{nr}|{date_val.isoformat()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_version_group_key(business_key: str | None) -> str | None:
    if not business_key:
        return None
    return f"ver:{business_key}"


def invoice_row_business_key(row: Any) -> str | None:
    return build_invoice_business_key(
        sender_type=getattr(row, "sender_type", None),
        sender_reference_id=getattr(row, "sender_reference_id", None),
        invoice_nr=getattr(row, "invoice_nr", None),
        invoice_date=getattr(row, "invoice_date", None),
    )
