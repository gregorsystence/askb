"""Modular timesheet commit handler (symmetry with commit_for_doctype).

Persists a single timesheet attachment into ``documents_timesheets`` plus its
per-day ``documents_timesheet_lines``, carrying the subtype discriminator and
page-bundle metadata. Routed via ``commit_route.commit_for_doctype`` so the
timesheet commit path is symmetric with the invoice/subscheine handlers.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models.document_timesheet import DocumentTimesheet
from app.models.document_timesheet_line import DocumentTimesheetLine
from app.services import document_typed_storage
from app.services.matchers.commit_types import CommitResult, CommitTarget
from app.services.matchers.types import Decision

_UUID_RE = re.compile(r"^[0-9a-fA-F-]{36}$")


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
    try:
        return Decimal(str(value).replace(",", "."))
    except Exception:  # noqa: BLE001
        return None


def _merged_fields(decision: Decision | None, user_fields: dict[str, Any] | None) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    if decision is not None:
        merged.update(decision.accepted_fields or {})
    if user_fields:
        merged.update({k: v for k, v in user_fields.items() if v is not None})
    return merged


def _persist_lines(
    db: Session,
    *,
    timesheet_row: DocumentTimesheet,
    lines: list[dict[str, Any]],
    worker_entity_id: str | None,
) -> int:
    db.execute(
        delete(DocumentTimesheetLine).where(DocumentTimesheetLine.timesheet_id == timesheet_row.id)
    )
    sub_id = None
    if worker_entity_id and _UUID_RE.match(str(worker_entity_id)):
        sub_id = UUID(str(worker_entity_id))
    written = 0
    for idx, raw in enumerate(lines, start=1):
        if not isinstance(raw, dict):
            continue
        db.add(
            DocumentTimesheetLine(
                timesheet_id=timesheet_row.id,
                line_no=int(raw.get("line_no") or idx),
                subunternehmer_id=sub_id,
                subunternehmer_name=str(raw.get("subunternehmer_name") or "").strip() or None,
                datum=_safe_date(raw.get("datum")),
                baustelle=str(raw.get("baustelle") or "").strip() or None,
                abzug_pause=_safe_decimal(raw.get("abzug_pause")),
                stunden_arbeitszeit=_safe_decimal(raw.get("stunden_arbeitszeit")),
                extraction_source=str(raw.get("extraction_source") or "ocr_heuristic").strip() or None,
                confidence=_safe_decimal(raw.get("confidence")),
                raw_text=str(raw.get("raw_text") or "").strip() or None,
            )
        )
        written += 1
    db.flush()
    return written


def commit_timesheet_document(
    db: Session,
    *,
    doc_type_code: str,
    decision: Decision | None,
    target: CommitTarget,
    user_fields: dict[str, Any] | None = None,
) -> CommitResult:
    if not (target.content_hash and str(target.content_hash).strip()):
        return CommitResult(status="blocked", message="content_hash_required", skipped=True)

    fields = _merged_fields(decision, user_fields)
    extra = dict(target.extra or {})

    payload: dict[str, Any] = {
        "storage_data_table": "documents_timesheets",
        "original_filename": target.original_filename,
        "mime_type": target.mime_type,
        "size_bytes": target.size_bytes,
        "content_hash": str(target.content_hash).strip(),
        "document_text_original": target.ocr_text,
        "file_path": target.file_path,
        "period_start": fields.get("period_start"),
        "period_end": fields.get("period_end"),
        "hours_total": fields.get("hours_total"),
        "worker_name": fields.get("worker_name"),
    }
    if target.file_path:
        from pathlib import Path

        payload["new_filename"] = Path(str(target.file_path)).name
    for key in ("mandant_id", "sender_type", "sender_reference_id", "mailbox", "message_id_o365"):
        if extra.get(key) is not None:
            payload[key] = extra.get(key)
    if fields.get("document_subtype"):
        payload["document_subtype"] = fields.get("document_subtype")
    for key in ("document_group_id", "page_index", "page_count"):
        if fields.get(key) is not None:
            payload[key] = fields.get(key)

    source_stage_item_id = getattr(target.stage_item, "id", None)
    source_email_id = extra.get("source_email_id")
    row = document_typed_storage.upsert_timesheet_by_storage_payload(
        db,
        payload=payload,
        source_stage_item_id=source_stage_item_id,
        source_email_id=UUID(str(source_email_id)) if source_email_id and _UUID_RE.match(str(source_email_id)) else None,
    )

    lines = fields.get("lines")
    line_count = 0
    if isinstance(lines, list) and lines:
        line_count = _persist_lines(
            db,
            timesheet_row=row,
            lines=lines,
            worker_entity_id=fields.get("worker_entity_id"),
        )

    return CommitResult(
        status="committed",
        document_id=row.id,
        message=f"timesheet_committed:{doc_type_code}",
        details={
            "document_subtype": fields.get("document_subtype"),
            "lines": line_count,
            "worker_entity_id": fields.get("worker_entity_id"),
        },
    )


__all__ = ["commit_timesheet_document"]
