"""Modular purchase-order commit handler (symmetry with commit_for_doctype).

Persists a single Bestellung attachment into ``documents_orders`` plus its
``documents_order_lines`` positions, carrying direction + amounts + the resolved
entity references (mandant_id, sender_type/sender_reference_id, construction site).
Routed via ``commit_route.commit_for_doctype`` so the order commit path is
symmetric with the invoice / timesheet / subscheine handlers.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models.document_order import DocumentOrder
from app.models.document_order_line import DocumentOrderLine
from app.services import document_typed_storage
from app.services.matchers.commit_types import CommitResult, CommitTarget
from app.services.matchers.types import Decision

_UUID_RE = re.compile(r"^[0-9a-fA-F-]{36}$")

_COLUMN_KEYS = (
    "order_number",
    "project_number",
    "contract_number",
    "order_date",
    "direction",
    "service_period_start",
    "service_period_end",
    "value_net_euro",
    "value_vat_percent",
    "value_vat_euro",
    "value_gross_euro",
)
_REF_KEYS = ("mandant_id", "sender_type", "sender_reference_id", "construction_site_id")


def _safe_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _safe_decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    raw = str(value).strip()
    # German money: 1.234,50 -> 1234.50
    if "," in raw and "." in raw:
        raw = raw.replace(".", "").replace(",", ".")
    elif "," in raw:
        raw = raw.replace(",", ".")
    raw = re.sub(r"[^0-9.\-]", "", raw)
    try:
        return Decimal(raw)
    except Exception:  # noqa: BLE001
        return None


def _merged_fields(decision: Decision | None, user_fields: dict[str, Any] | None) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    if decision is not None:
        merged.update(decision.accepted_fields or {})
    if user_fields:
        merged.update({k: v for k, v in user_fields.items() if v is not None})
    return merged


def _commit_gate(fields: dict[str, Any], target: CommitTarget) -> tuple[bool, list[str]]:
    blocking: list[str] = []
    if not (target.content_hash and str(target.content_hash).strip()):
        blocking.append("content_hash_required")
    if not str(fields.get("order_number") or "").strip():
        blocking.append("order_number_required")
    return (not blocking), blocking


def _persist_order_lines(db: Session, *, order_row: DocumentOrder, lines: list[dict[str, Any]]) -> int:
    db.execute(delete(DocumentOrderLine).where(DocumentOrderLine.order_id == order_row.id))
    written = 0
    for idx, raw in enumerate(lines, start=1):
        if not isinstance(raw, dict):
            continue
        sub_id = None
        sub_raw = raw.get("subunternehmer_id")
        if sub_raw and _UUID_RE.match(str(sub_raw)):
            sub_id = UUID(str(sub_raw))
        db.add(
            DocumentOrderLine(
                order_id=order_row.id,
                line_no=int(raw.get("line_no") or idx),
                position=str(raw.get("position") or "").strip() or None,
                description=str(raw.get("description") or "").strip() or None,
                quantity=_safe_decimal(raw.get("quantity")),
                unit=str(raw.get("unit") or "").strip() or None,
                delivery_date=_safe_date(raw.get("delivery_date")),
                unit_price=_safe_decimal(raw.get("unit_price")),
                total_price=_safe_decimal(raw.get("total_price")),
                subunternehmer_id=sub_id,
                extraction_source=str(raw.get("extraction_source") or "order_text").strip() or None,
                confidence=_safe_decimal(raw.get("confidence")),
                raw_text=str(raw.get("raw_text") or "").strip() or None,
            )
        )
        written += 1
    db.flush()
    return written


def commit_order_document(
    db: Session,
    *,
    doc_type_code: str,
    decision: Decision | None,
    target: CommitTarget,
    user_fields: dict[str, Any] | None = None,
) -> CommitResult:
    fields = _merged_fields(decision, user_fields)
    extra = dict(target.extra or {})

    ok, blocking = _commit_gate(fields, target)
    if not ok:
        return CommitResult(status="blocked", message=";".join(blocking), skipped=True)

    payload: dict[str, Any] = {
        "storage_data_table": "documents_orders",
        "original_filename": target.original_filename,
        "mime_type": target.mime_type,
        "size_bytes": target.size_bytes,
        "content_hash": str(target.content_hash).strip(),
        "document_text_original": target.ocr_text,
        "file_path": target.file_path,
    }
    if target.file_path:
        from pathlib import Path

        payload["new_filename"] = Path(str(target.file_path)).name

    for key in _COLUMN_KEYS:
        if fields.get(key) is not None:
            payload[key] = fields.get(key)
    # Entity references: prefer extracted/user fields, fall back to target.extra.
    for key in _REF_KEYS:
        if fields.get(key) is not None:
            payload[key] = fields.get(key)
        elif extra.get(key) is not None:
            payload[key] = extra.get(key)
    for key in ("mailbox", "message_id_o365"):
        if extra.get(key) is not None:
            payload[key] = extra.get(key)
    if fields.get("notes") is not None:
        payload["notes"] = fields.get("notes")

    source_stage_item_id = getattr(target.stage_item, "id", None)
    source_email_id = extra.get("source_email_id")
    row = document_typed_storage.upsert_order_by_storage_payload(
        db,
        payload=payload,
        source_stage_item_id=source_stage_item_id,
        source_email_id=UUID(str(source_email_id)) if source_email_id and _UUID_RE.match(str(source_email_id)) else None,
    )

    lines = fields.get("lines")
    line_count = 0
    if isinstance(lines, list) and lines:
        line_count = _persist_order_lines(db, order_row=row, lines=lines)

    return CommitResult(
        status="committed",
        document_id=row.id,
        message=f"order_committed:{doc_type_code}",
        details={
            "direction": fields.get("direction"),
            "sender_type": payload.get("sender_type"),
            "lines": line_count,
        },
    )


__all__ = ["commit_order_document"]
