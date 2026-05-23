"""Invoice correctness checks (tax id, amounts, required fields)."""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.contractor import Contractor
from app.models.document_timesheet import DocumentTimesheet
from app.models.document_timesheet_line import DocumentTimesheetLine
from app.models.documents_email import DocumentsEmail
from app.services.matchers.invoice_bool import detect_invoice_correction
from app.services.matchers.types import Decision, InputContext
from app.services.money_parse import parse_money_decimal

_THREAD_CORRECTION_MARKERS = (
    "korrigieren",
    "falsch",
    "korrektur",
    "neue rechnung",
    "bitte berichtigen",
    "stimmt nicht",
    "amount wrong",
    "rechnung falsch",
    "rechnung korrigieren",
)


def normalize_tax_id(value: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value or "").strip().upper())


def _amounts_consistent(*, net: Decimal | None, vat: Decimal | None, gross: Decimal | None, tax_exchange: bool) -> tuple[bool, str]:
    if tax_exchange:
        if net is not None and gross is not None and abs(net - gross) > Decimal("0.05"):
            return False, "amount_inconsistent"
        return True, "amount_ok"
    if net is None or gross is None:
        return True, "amount_partial"
    vat_val = vat if vat is not None else Decimal("0")
    expected = net + vat_val
    if abs(expected - gross) > max(Decimal("0.05"), gross * Decimal("0.005")):
        return False, "amount_inconsistent"
    return True, "amount_ok"


def evaluate_invoice_correct(ctx: InputContext, *, db: Session | None = None) -> Decision:
    decision = Decision(doc_type_code=ctx.doc_type_code or "invoice")
    features = dict(ctx.extracted_features or {})
    accepted = dict(features.get("invoice_prefill") or features.get("accepted_fields") or {})

    invoice_nr = str(accepted.get("invoice_nr") or features.get("invoice_nr") or "").strip()
    invoice_date = accepted.get("invoice_date") or features.get("invoice_date")
    gross = parse_money_decimal(accepted.get("value_gross_euro") or features.get("value_gross_euro"))
    net = parse_money_decimal(accepted.get("value_net_euro") or features.get("value_net_euro"))
    vat = parse_money_decimal(accepted.get("value_vat_euro") or features.get("value_vat_euro"))
    tax_exchange = bool(accepted.get("tax_exchange") or features.get("tax_exchange"))
    tax_id = str(accepted.get("tax_id") or features.get("tax_id") or "").strip()
    sender_type = str(features.get("sender_type") or accepted.get("sender_type") or "").strip()
    sender_ref = str(features.get("sender_reference_id") or accepted.get("sender_reference_id") or "").strip()

    reasons: list[str] = []
    invoice_correct = True

    if not invoice_nr or not invoice_date or gross is None:
        invoice_correct = False
        reasons.append("required_fields_missing")
        decision.add_node("required_fields", False, "required_fields_missing", 0.0)

    ok_amount, amount_reason = _amounts_consistent(net=net, vat=vat, gross=gross, tax_exchange=tax_exchange)
    decision.add_node("amount_sanity", ok_amount, amount_reason, 0.9 if ok_amount else 0.1)
    if not ok_amount:
        invoice_correct = False
        reasons.append(amount_reason)

    if db is not None and sender_type == "subunternehmer" and sender_ref and tax_id:
        master_tax = _contractor_tax_ids(db, sender_ref)
        norm_invoice = normalize_tax_id(tax_id)
        if master_tax and norm_invoice and norm_invoice not in master_tax:
            invoice_correct = False
            reasons.append("tax_id_mismatch")
            decision.add_node("tax_id_match", False, "tax_id_mismatch", 0.1, detail=tax_id)

    decision.accepted_fields["invoice_correct"] = invoice_correct
    if reasons:
        decision.accepted_fields["invoice_correct_reason"] = reasons[0]
        decision.accepted_fields["invoice_correct_reasons"] = reasons
        decision.accepted_fields["invoice_correct_source"] = "auto_intake"
    else:
        decision.accepted_fields["invoice_correct_source"] = "auto_intake"
    return decision


def _contractor_tax_ids(db: Session, contractor_id: str) -> set[str]:
    from uuid import UUID

    try:
        cid = UUID(contractor_id)
    except ValueError:
        return set()
    row = db.get(Contractor, cid)
    if row is None or row.deleted_at is not None:
        return set()
    out: set[str] = set()
    for raw in (row.contractor_tax_id_pl_nip,):
        norm = normalize_tax_id(raw)
        if norm:
            out.add(norm)
    return out


def evaluate_timesheet_amount_crosscheck(
    db: Session,
    *,
    sender_type: str | None,
    sender_reference_id: str | None,
    invoice_date: Any,
    invoice_net: Decimal | None,
) -> tuple[bool, str | None, dict[str, Any] | None]:
    if sender_type != "subunternehmer" or not sender_reference_id or invoice_net is None:
        return True, None, None
    from uuid import UUID
    from datetime import date, timedelta

    try:
        contractor_id = UUID(str(sender_reference_id))
    except ValueError:
        return True, None, None
    contractor = db.get(Contractor, contractor_id)
    if contractor is None or contractor.deleted_at is not None:
        return True, None, None
    rate = contractor.contractor_default_hourly_rate
    if rate is None or rate <= 0:
        return True, None, None

    inv_date = invoice_date if isinstance(invoice_date, date) else None
    if inv_date is None:
        return True, None, None
    window_start = inv_date - timedelta(days=7)
    window_end = inv_date + timedelta(days=7)

    timesheets = db.execute(
        select(DocumentTimesheet).where(
            DocumentTimesheet.deleted_at.is_(None),
            DocumentTimesheet.sender_type == "subunternehmer",
            DocumentTimesheet.sender_reference_id == str(sender_reference_id),
            DocumentTimesheet.period_start.is_not(None),
            DocumentTimesheet.period_end.is_not(None),
            DocumentTimesheet.period_start <= window_end,
            DocumentTimesheet.period_end >= window_start,
        )
    ).scalars().all()
    if not timesheets:
        return True, None, None

    ts = timesheets[0]
    hours = db.execute(
        select(func.coalesce(func.sum(DocumentTimesheetLine.stunden_arbeitszeit), 0)).where(
            DocumentTimesheetLine.timesheet_id == ts.id,
            DocumentTimesheetLine.deleted_at.is_(None),
        )
    ).scalar_one()
    hours_dec = Decimal(str(hours or 0))
    if hours_dec <= 0 and ts.hours_total:
        hours_dec = Decimal(str(ts.hours_total))
    if hours_dec <= 0:
        return True, None, None

    expected = (hours_dec * rate).quantize(Decimal("0.01"))
    tolerance = max(Decimal("5.00"), expected * Decimal("0.02"))
    delta = abs(invoice_net - expected)
    evidence = {
        "timesheet_id": str(ts.id),
        "hours_total": float(hours_dec),
        "hourly_rate": float(rate),
        "expected_net": float(expected),
        "invoice_net": float(invoice_net),
        "delta": float(delta),
    }
    if delta > tolerance:
        return False, "timesheet_amount_mismatch", evidence
    return True, None, evidence


def evaluate_thread_reply_correction(
    db: Session,
    *,
    mailbox: str | None,
    thread_key: str | None,
    invoice_nr: str | None,
    invoice_message_date: Any = None,
) -> tuple[bool, str | None, dict[str, Any] | None]:
    if not mailbox or not thread_key:
        return True, None, None
    rows = db.execute(
        select(DocumentsEmail).where(
            DocumentsEmail.deleted_at.is_(None),
            DocumentsEmail.mailbox == mailbox,
            DocumentsEmail.thread_key == thread_key,
        ).order_by(DocumentsEmail.message_date.asc())
    ).scalars().all()
    if len(rows) < 2:
        return True, None, None

    invoice_nr_norm = re.sub(r"\s+", "", str(invoice_nr or "").lower())
    for row in rows[1:]:
        blob = " ".join([row.subject or "", row.body_text or ""]).lower()
        if not any(marker in blob for marker in _THREAD_CORRECTION_MARKERS):
            continue
        if invoice_nr_norm and invoice_nr_norm not in blob.replace(" ", ""):
            continue
        return False, "email_reply_correction_requested", {
            "message_id_o365": row.message_id_o365,
            "snippet": (row.body_text or row.subject or "")[:240],
        }
    return True, None, None
