"""Orchestrate invoice commit resolution: duplicate role + invoice_correct."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_invoice import DocumentInvoice
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services import document_invoices
from app.services import document_invoices_wrong
from app.services.matchers.invoice_correct_bool import (
    evaluate_invoice_correct,
    evaluate_thread_reply_correction,
    evaluate_timesheet_amount_crosscheck,
)
from app.services.matchers.invoice_duplicate_bool import build_group_key, evaluate_single_candidate
from app.services.matchers.types import InputContext
from app.services.money_parse import parse_money_decimal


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


def load_existing_group_members(
    db: Session,
    *,
    sender_type: str | None,
    sender_reference_id: str | None,
    invoice_nr: str | None,
    exclude_content_hash: str | None = None,
) -> list[dict[str, Any]]:
    group_key = build_group_key(sender_type=sender_type, sender_reference_id=sender_reference_id, invoice_nr=invoice_nr)
    if not group_key:
        return []
    members: list[dict[str, Any]] = []
    stmt = select(DocumentInvoice).where(
        DocumentInvoice.deleted_at.is_(None),
        DocumentInvoice.sender_reference_id == str(sender_reference_id or "").strip(),
    )
    if sender_type:
        stmt = stmt.where(DocumentInvoice.sender_type == sender_type)
    for row in db.execute(stmt).scalars().all():
        if document_invoices._normalize_invoice_nr(row.invoice_nr) != document_invoices._normalize_invoice_nr(invoice_nr):
            continue
        if exclude_content_hash and str(row.content_hash or "") == str(exclude_content_hash):
            continue
        members.append(
            {
                "attachment_id": str(row.id),
                "sender_type": row.sender_type,
                "sender_reference_id": row.sender_reference_id,
                "invoice_nr": row.invoice_nr,
                "received_at": row.created_at.isoformat() if row.created_at else None,
                "value_gross_euro": float(row.value_gross_euro) if row.value_gross_euro is not None else None,
                "value_net_euro": float(row.value_net_euro) if row.value_net_euro is not None else None,
                "invoice_date": row.invoice_date.isoformat() if row.invoice_date else None,
                "tax_id": row.tax_id,
                "content_hash": row.content_hash,
                "storage": "documents_invoices",
                "row_id": str(row.id),
            }
        )
    for row in document_invoices_wrong.find_by_group_key(
        db,
        sender_type=sender_type,
        sender_reference_id=sender_reference_id,
        invoice_nr=invoice_nr,
    ):
        if exclude_content_hash and str(row.content_hash or "") == str(exclude_content_hash):
            continue
        members.append(
            {
                "attachment_id": str(row.id),
                "sender_type": row.sender_type,
                "sender_reference_id": row.sender_reference_id,
                "invoice_nr": row.invoice_nr,
                "received_at": row.created_at.isoformat() if row.created_at else None,
                "value_gross_euro": float(row.value_gross_euro) if row.value_gross_euro is not None else None,
                "value_net_euro": float(row.value_net_euro) if row.value_net_euro is not None else None,
                "invoice_date": row.invoice_date.isoformat() if row.invoice_date else None,
                "tax_id": row.tax_id,
                "content_hash": row.content_hash,
                "storage": "documents_invoices_wrong",
                "row_id": str(row.id),
            }
        )
    return members


def build_duplicate_preview_context(
    db: Session,
    *,
    item: MailStageItem,
    attachment: MailStageAttachment,
    suggestion: dict[str, Any],
) -> dict[str, Any]:
    features = dict(attachment.extracted_features or {})
    merged_suggestion = dict(suggestion)
    # Per-attachment entity override (set by user in the UI) takes precedence over mail-item entity.
    eff_entity_kind = features.get("override_entity_kind") or item.entity_kind
    eff_prematch_entity_id = features.get("override_prematch_entity_id") or item.prematch_entity_id
    sender_type = merged_suggestion.get("sender_type") or (
        "lieferant"
        if eff_entity_kind == "lieferant"
        else ("mandant" if eff_entity_kind == "mandant" else ("kunde" if eff_entity_kind == "kunde" else "subunternehmer"))
    )
    sender_ref = merged_suggestion.get("sender_reference_id") or eff_prematch_entity_id
    invoice_nr = merged_suggestion.get("invoice_nr")
    existing = load_existing_group_members(
        db,
        sender_type=sender_type,
        sender_reference_id=sender_ref,
        invoice_nr=invoice_nr,
        exclude_content_hash=attachment.file_hash,
    )
    candidate = {
        "attachment_id": str(attachment.id),
        "sender_type": sender_type,
        "sender_reference_id": sender_ref,
        "invoice_nr": invoice_nr,
        "received_at": item.received_at,
        "subject_hint": item.subject,
        "filename": attachment.attachment_name,
        "text": features.get("invoice_text_german") or attachment.ocr_text,
        "value_gross_euro": merged_suggestion.get("value_gross_euro"),
        "value_net_euro": merged_suggestion.get("value_net_euro"),
        "invoice_date": merged_suggestion.get("invoice_date"),
        "tax_id": merged_suggestion.get("tax_id"),
        "content_hash": attachment.file_hash,
    }
    ctx = InputContext(
        doc_type_code="subcontractor_invoice",
        text_original=attachment.ocr_text or "",
        text_german=features.get("invoice_text_german"),
        attachment_filename=attachment.attachment_name,
        extracted_features={
            "duplicate_candidates": [candidate],
            "existing_group_members": existing,
            "sender_type": sender_type,
            "sender_reference_id": sender_ref,
            "invoice_nr": invoice_nr,
            "subject_hint": item.subject,
            **merged_suggestion,
        },
    )
    dup_decision = evaluate_single_candidate(ctx)
    correct_ctx = InputContext(
        doc_type_code="subcontractor_invoice",
        text_original=attachment.ocr_text or "",
        extracted_features={
            **merged_suggestion,
            "sender_type": sender_type,
            "sender_reference_id": sender_ref,
            "subject_hint": item.subject,
        },
    )
    correct_decision = evaluate_invoice_correct(correct_ctx, db=db)
    invoice_correct = bool(correct_decision.accepted_fields.get("invoice_correct", True))
    reasons = list(correct_decision.accepted_fields.get("invoice_correct_reasons") or [])
    source = correct_decision.accepted_fields.get("invoice_correct_source")

    net = parse_money_decimal(merged_suggestion.get("value_net_euro"))
    ts_ok, ts_reason, ts_evidence = evaluate_timesheet_amount_crosscheck(
        db,
        sender_type=str(sender_type),
        sender_reference_id=str(sender_ref) if sender_ref else None,
        invoice_date=merged_suggestion.get("invoice_date"),
        invoice_net=net,
    )
    if not ts_ok:
        invoice_correct = False
        reasons.append(ts_reason or "timesheet_amount_mismatch")
        source = "auto_timesheet"

    thread_key = item.conversation_id or item.internet_message_id or item.message_id
    thr_ok, thr_reason, thr_evidence = evaluate_thread_reply_correction(
        db,
        mailbox=item.mailbox,
        thread_key=thread_key,
        invoice_nr=invoice_nr,
    )
    if not thr_ok:
        invoice_correct = False
        reasons.append(thr_reason or "email_reply_correction_requested")
        source = "auto_thread"

    return {
        "duplicate_group_id": dup_decision.accepted_fields.get("duplicate_group_id"),
        "resolution_role": dup_decision.accepted_fields.get("invoice_resolution_role"),
        "resolution_score": dup_decision.accepted_fields.get("resolution_score"),
        "resolution_reasons": dup_decision.accepted_fields.get("resolution_reasons") or [],
        "is_correction": dup_decision.accepted_fields.get("is_correction"),
        "candidate_scores": dup_decision.accepted_fields.get("candidate_scores") or [],
        "existing_members": existing,
        "invoice_correct": invoice_correct,
        "invoice_correct_reasons": reasons,
        "invoice_correct_source": source,
        "timesheet_evidence": ts_evidence,
        "thread_reply_evidence": thr_evidence,
    }


def evaluate_invoice_commit_resolution(
    db: Session,
    *,
    item: MailStageItem,
    attachment: MailStageAttachment,
    suggestion: dict[str, Any],
    user_resolution_role: str | None = None,
) -> dict[str, Any]:
    from app.services.email_stage import build_attachment_invoice_preview

    merged_suggestion = dict(suggestion)
    preview = build_attachment_invoice_preview(item, attachment, allow_llm_fallback=False)
    prefill = dict(preview.get("prefill") or {})
    for key, value in prefill.items():
        if value in (None, ""):
            continue
        if not merged_suggestion.get(key):
            merged_suggestion[key] = value
    preview = build_duplicate_preview_context(db, item=item, attachment=attachment, suggestion=merged_suggestion)
    role = user_resolution_role or preview.get("resolution_role") or "final_candidate"
    if role == "ambiguous" and not user_resolution_role:
        role = "final_candidate"
    storage_table = "documents_invoices_wrong" if role == "wrong_candidate" else "documents_invoices"
    invoice_correct = bool(preview.get("invoice_correct", True))
    if role == "wrong_candidate":
        invoice_correct = False
    reasons = list(preview.get("invoice_correct_reasons") or [])
    if role == "wrong_candidate" and "duplicate_superseded" not in reasons:
        reasons.append("duplicate_superseded")
    source = preview.get("invoice_correct_source") or ("auto_duplicate" if role == "wrong_candidate" else "auto_intake")
    return {
        **preview,
        "resolution_role": role,
        "storage_table": storage_table,
        "invoice_correct": invoice_correct,
        "invoice_correct_reason": reasons[0] if reasons else None,
        "invoice_correct_source": source,
    }


def apply_supersede_moves(
    db: Session,
    *,
    sender_type: str | None,
    sender_reference_id: str | None,
    invoice_nr: str | None,
    new_final_id: UUID | None,
) -> list[str]:
    moved: list[str] = []
    stmt = select(DocumentInvoice).where(
        DocumentInvoice.deleted_at.is_(None),
        DocumentInvoice.sender_reference_id == str(sender_reference_id or "").strip(),
    )
    if sender_type:
        stmt = stmt.where(DocumentInvoice.sender_type == sender_type)
    for row in db.execute(stmt).scalars().all():
        if document_invoices._normalize_invoice_nr(row.invoice_nr) != document_invoices._normalize_invoice_nr(invoice_nr):
            continue
        if new_final_id and row.id == new_final_id:
            continue
        wrong = document_invoices_wrong.move_invoice_to_wrong(
            db,
            invoice_row=row,
            reason="duplicate_superseded",
            source="auto_duplicate",
            superseded_by_invoice_id=new_final_id,
        )
        if wrong is not None:
            moved.append(str(row.id))
    return moved


def recompute_invoice_correctness(db: Session, *, invoice_id: UUID) -> DocumentInvoice | None:
    row = db.get(DocumentInvoice, invoice_id)
    if row is None or row.deleted_at is not None:
        return None
    suggestion = {
        "invoice_nr": row.invoice_nr,
        "invoice_date": row.invoice_date,
        "value_gross_euro": row.value_gross_euro,
        "value_net_euro": row.value_net_euro,
        "value_vat_euro": row.value_vat_euro,
        "tax_exchange": row.tax_exchange,
        "tax_id": row.tax_id,
        "sender_type": row.sender_type,
        "sender_reference_id": row.sender_reference_id,
    }
    ctx = InputContext(doc_type_code="invoice", extracted_features=suggestion)
    correct = evaluate_invoice_correct(ctx, db=db)
    invoice_correct = bool(correct.accepted_fields.get("invoice_correct", True))
    reasons = list(correct.accepted_fields.get("invoice_correct_reasons") or [])
    source = correct.accepted_fields.get("invoice_correct_source") or "auto_intake"
    evidence: dict[str, Any] = {}

    ts_ok, ts_reason, ts_ev = evaluate_timesheet_amount_crosscheck(
        db,
        sender_type=row.sender_type,
        sender_reference_id=row.sender_reference_id,
        invoice_date=row.invoice_date,
        invoice_net=row.value_net_euro,
    )
    if not ts_ok:
        invoice_correct = False
        reasons.append(ts_reason or "timesheet_amount_mismatch")
        source = "auto_timesheet"
        evidence["timesheet"] = ts_ev

    from app.models.documents_email import DocumentsEmail

    email_row = db.get(DocumentsEmail, row.source_email_id) if row.source_email_id else None
    thread_key = email_row.thread_key if email_row else None
    thr_ok, thr_reason, thr_ev = evaluate_thread_reply_correction(
        db,
        mailbox=row.mailbox,
        thread_key=thread_key,
        invoice_nr=row.invoice_nr,
    )
    if not thr_ok:
        invoice_correct = False
        reasons.append(thr_reason or "email_reply_correction_requested")
        source = "auto_thread"
        evidence["thread_reply"] = thr_ev

    return document_invoices_wrong.set_invoice_correctness(
        db,
        row=row,
        invoice_correct=invoice_correct,
        reason=reasons[0] if reasons else None,
        source=source,
        evidence=evidence or None,
    )


def recompute_invoices_for_timesheet_commit(
    db: Session,
    *,
    sender_reference_id: str | None,
    period_start: Any,
    period_end: Any,
) -> int:
    if not sender_reference_id:
        return 0
    stmt = select(DocumentInvoice).where(
        DocumentInvoice.deleted_at.is_(None),
        DocumentInvoice.sender_type == "subunternehmer",
        DocumentInvoice.sender_reference_id == str(sender_reference_id).strip(),
    )
    count = 0
    for row in db.execute(stmt).scalars().all():
        recompute_invoice_correctness(db, invoice_id=row.id)
        count += 1
    return count
