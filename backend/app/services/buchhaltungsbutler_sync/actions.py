"""Orchestration for single-invoice BB sync actions."""
from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.document_invoice import DocumentInvoice
from app.services.buchhaltungsbutler import BuchhaltungsButlerClient, BuchhaltungsButlerError
from app.services.buchhaltungsbutler_sync.accounts import validate_posting_account
from app.services.buchhaltungsbutler_sync.match import (
    derive_from_receipts,
    fetch_inbound_receipts,
    parse_bb_error,
)
from app.services.buchhaltungsbutler_sync.pull import derive_status_from_receipt
from app.services.buchhaltungsbutler_sync.push import upload_invoice_to_bb
from app.services.buchhaltungsbutler_sync.types import DerivedStatus, SyncActionResult
from app.services.document_invoices import get_invoice_by_id, list_invoice_rows


def _assert_bb_sync_allowed(row) -> None:
    if not bool(getattr(row, "invoice_correct", True)):
        reason = str(getattr(row, "invoice_correct_reason", "") or "invoice_incorrect")
        raise ValueError(f"invoice_not_correct::{reason}")
    if row.classification_status != "finalized":
        raise ValueError("invoice_not_finalized")
    if row.deleted_at is not None:
        raise ValueError("invoice_not_found")
    if not bool(row.file_path):
        raise ValueError("invoice_file_missing")


def serialize_invoice_row(row: DocumentInvoice) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "document_id": str(row.document_id) if row.document_id else None,
        "invoice_nr": row.invoice_nr,
        "invoice_date": row.invoice_date.isoformat() if row.invoice_date else None,
        "sender_company": row.sender_company,
        "sender_name": row.sender_name,
        "sender_type": row.sender_type,
        "value_gross_euro": str(row.value_gross_euro) if row.value_gross_euro is not None else None,
        "classification_status": row.classification_status,
        "paid_status": row.paid_status,
        "bb_sync_status": row.bb_sync_status,
        "bb_external_id": row.bb_external_id,
        "bb_present": row.bb_present,
        "bb_posting_account": row.bb_posting_account,
        "bb_posting_account_remote": row.bb_posting_account_remote,
        "bb_posting_account_set": row.bb_posting_account_set,
        "bb_paid": row.bb_paid,
        "bb_match_confidence": row.bb_match_confidence,
        "bb_last_pull_at": row.bb_last_pull_at.isoformat() if row.bb_last_pull_at else None,
        "bb_last_action": row.bb_last_action,
        "bb_last_response": row.bb_last_response,
        "bb_last_push_at": row.bb_last_push_at.isoformat() if row.bb_last_push_at else None,
        "bb_last_error": row.bb_last_error,
        "display_amount": str(row.value_gross_euro) if row.value_gross_euro is not None else None,
        "original_filename": row.original_filename,
    }


def list_sync_invoices(
    db: Session,
    *,
    mandant_id: UUID | None = None,
    invoice_month: str | None = None,
    sender_type: str | None = None,
    classification_status: str | None = "finalized",
    bb_present: bool | None = None,
    bb_paid: bool | None = None,
    invoice_correct: bool | None = True,
    limit: int = 200,
) -> list[dict[str, Any]]:
    rows = list_invoice_rows(
        db,
        mandant_id=mandant_id,
        invoice_month=invoice_month,
        sender_type=sender_type,
        classification_status=classification_status,
        invoice_correct=invoice_correct,
        limit=limit,
    )
    if bb_present is not None:
        rows = [row for row in rows if row.bb_present is bb_present]
    if bb_paid is not None:
        rows = [row for row in rows if row.bb_paid is bb_paid]
    return [serialize_invoice_row(row) for row in rows]


def find_prior_year_sample_invoice(db: Session) -> dict[str, Any] | None:
    prior_year = date.today().year - 1
    row = db.execute(
        select(DocumentInvoice)
        .where(
            DocumentInvoice.deleted_at.is_(None),
            DocumentInvoice.classification_status == "finalized",
            DocumentInvoice.invoice_date.is_not(None),
            func.extract("year", DocumentInvoice.invoice_date) == prior_year,
        )
        .order_by(DocumentInvoice.invoice_date.desc(), DocumentInvoice.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        return None
    payload = serialize_invoice_row(row)
    payload["sample_prior_year"] = True
    payload["sample_prior_year_label"] = f"Test-Rechnung {prior_year}"
    return payload


def preflight(db: Session) -> dict[str, Any]:
    client = BuchhaltungsButlerClient()
    configured = False
    reachable = False
    accounts_count = 0
    error: str | None = None
    try:
        client.test_auth()
        configured = True
        response = client.request("POST", "accounts/get", data={})
        reachable = True
        accounts_count = int(response.get("rows") or len(response.get("data") or []))
    except BuchhaltungsButlerError as exc:
        error = str(exc)

    finalized_count = db.execute(
        select(func.count())
        .select_from(DocumentInvoice)
        .where(
            DocumentInvoice.deleted_at.is_(None),
            DocumentInvoice.classification_status == "finalized",
        )
    ).scalar_one()

    return {
        "configured": configured,
        "reachable": reachable,
        "accounts_count": accounts_count,
        "finalized_invoice_count": int(finalized_count or 0),
        "error": error,
    }


def _persist_action(
    db: Session,
    *,
    row: DocumentInvoice,
    action: str,
    result: SyncActionResult,
) -> None:
    envelope = result.as_dict()
    row.bb_last_action = action
    row.bb_last_response = envelope
    if "bb_last_pull_at" in result.persisted_fields:
        row.bb_last_pull_at = datetime.now(UTC)
    db.commit()
    db.refresh(row)


def _failure(
    *,
    action: str,
    invoice_id: UUID,
    request: dict[str, Any],
    exc: Exception,
    dry_run: bool = False,
) -> SyncActionResult:
    error = parse_bb_error(exc) if isinstance(exc, BuchhaltungsButlerError) else {"code": None, "message": str(exc)}
    derived = DerivedStatus(summary_de=error.get("message") or str(exc))
    return SyncActionResult(
        ok=False,
        action=action,
        invoice_id=invoice_id,
        dry_run=dry_run,
        request=request,
        derived=derived,
        error=error,
    )


def update_bb_config(
    db: Session,
    *,
    invoice_id: UUID,
    bb_posting_account: str | None,
) -> SyncActionResult:
    row = get_invoice_by_id(db, invoice_id=invoice_id)
    if row is None:
        raise ValueError("invoice_not_found")
    account = str(bb_posting_account or "").strip() or None
    row.bb_posting_account = account
    result = SyncActionResult(
        ok=True,
        action="bb_config",
        invoice_id=invoice_id,
        request={"bb_posting_account": account},
        derived=DerivedStatus(summary_de=f"Buchungskonto gespeichert: {account or '—'}"),
        persisted_fields=["bb_posting_account"],
    )
    _persist_action(db, row=row, action="bb_config", result=result)
    return result


def action_check_present(db: Session, *, invoice_id: UUID) -> SyncActionResult:
    row = get_invoice_by_id(db, invoice_id=invoice_id)
    if row is None:
        raise ValueError("invoice_not_found")
    if not str(row.invoice_nr or "").strip():
        result = SyncActionResult(
            ok=False,
            action="check_present",
            invoice_id=invoice_id,
            request={},
            derived=DerivedStatus(summary_de="Rechnungsnummer fehlt."),
            error={"code": "validation", "message": "Rechnungsnummer fehlt."},
        )
        _persist_action(db, row=row, action="check_present", result=result)
        return result

    request = {
        "endpoint": "receipts/get",
        "params": {"list_direction": "inbound", "invoicenumber": row.invoice_nr},
    }
    client = BuchhaltungsButlerClient()
    try:
        response, rows = fetch_inbound_receipts(client, invoicenumber=row.invoice_nr)
        derived = derive_from_receipts(
            rows,
            sender_company=row.sender_company,
            sender_name=row.sender_name,
            value_gross_euro=row.value_gross_euro,
            invoice_date=row.invoice_date,
        )
        row.bb_present = bool(derived.bb_present)
        row.bb_match_confidence = derived.bb_match_confidence
        if derived.bb_external_id:
            row.bb_external_id = derived.bb_external_id
        result = SyncActionResult(
            ok=True,
            action="check_present",
            invoice_id=invoice_id,
            request=request,
            response=response,
            derived=derived,
            persisted_fields=["bb_present", "bb_match_confidence", "bb_external_id"],
        )
        _persist_action(db, row=row, action="check_present", result=result)
        return result
    except BuchhaltungsButlerError as exc:
        result = _failure(action="check_present", invoice_id=invoice_id, request=request, exc=exc)
        row.bb_last_error = result.error.get("message") if result.error else str(exc)
        _persist_action(db, row=row, action="check_present", result=result)
        return result


def _load_receipt_for_row(db: Session, row: DocumentInvoice, client: BuchhaltungsButlerClient) -> tuple[dict, dict[str, Any], list[dict[str, Any]]]:
    if row.bb_external_id:
        response, rows = fetch_inbound_receipts(client, limit=50)
        matched = [item for item in rows if str(item.get("id_by_customer") or "") == str(row.bb_external_id)]
        if matched:
            return response, {"endpoint": "receipts/get", "params": {"list_direction": "inbound", "id_by_customer": row.bb_external_id}}, matched
    if row.invoice_nr:
        response, rows = fetch_inbound_receipts(client, invoicenumber=row.invoice_nr)
        request = {"endpoint": "receipts/get", "params": {"list_direction": "inbound", "invoicenumber": row.invoice_nr}}
        return response, request, rows
    raise ValueError("invoice_nr_or_bb_external_id_required")


def action_pull_status(db: Session, *, invoice_id: UUID) -> SyncActionResult:
    row = get_invoice_by_id(db, invoice_id=invoice_id)
    if row is None:
        raise ValueError("invoice_not_found")
    client = BuchhaltungsButlerClient()
    try:
        response, request, rows = _load_receipt_for_row(db, row, client)
        if not rows:
            derived = DerivedStatus(summary_de="Kein BB-Beleg zum Pull gefunden.")
            result = SyncActionResult(
                ok=True,
                action="pull_status",
                invoice_id=invoice_id,
                request=request,
                response=response,
                derived=derived,
                persisted_fields=["bb_last_pull_at"],
            )
            row.bb_present = False
            _persist_action(db, row=row, action="pull_status", result=result)
            return result

        if len(rows) > 1 and row.bb_external_id:
            rows = [item for item in rows if str(item.get("id_by_customer") or "") == str(row.bb_external_id)] or rows[:1]

        receipt = rows[0]
        derived = derive_status_from_receipt(receipt, row=row)
        row.bb_present = True
        row.bb_paid = bool(derived.bb_paid)
        row.bb_posting_account_remote = derived.bb_posting_account_remote
        row.bb_posting_account_set = bool(derived.bb_posting_account_set)
        if derived.bb_external_id:
            row.bb_external_id = derived.bb_external_id
        if derived.bb_paid:
            row.paid_status = "paid"
        result = SyncActionResult(
            ok=True,
            action="pull_status",
            invoice_id=invoice_id,
            request=request,
            response=response,
            derived=derived,
            persisted_fields=[
                "bb_present",
                "bb_paid",
                "bb_posting_account_remote",
                "bb_posting_account_set",
                "bb_external_id",
                "paid_status",
                "bb_last_pull_at",
            ],
        )
        _persist_action(db, row=row, action="pull_status", result=result)
        return result
    except (BuchhaltungsButlerError, ValueError) as exc:
        request = {"endpoint": "receipts/get"}
        result = _failure(action="pull_status", invoice_id=invoice_id, request=request, exc=exc)
        row.bb_last_error = result.error.get("message") if result.error else str(exc)
        _persist_action(db, row=row, action="pull_status", result=result)
        return result


def action_validate_account(db: Session, *, invoice_id: UUID) -> SyncActionResult:
    row = get_invoice_by_id(db, invoice_id=invoice_id)
    if row is None:
        raise ValueError("invoice_not_found")
    client = BuchhaltungsButlerClient()
    request = {"endpoint": "accounts/get", "params": {"account": row.bb_posting_account}}
    try:
        response, derived = validate_posting_account(client, account_number=row.bb_posting_account)
        ok = "nicht gefunden" not in derived.summary_de.lower()
        result = SyncActionResult(
            ok=ok,
            action="validate_account",
            invoice_id=invoice_id,
            request=request,
            response=response,
            derived=derived,
            persisted_fields=[],
        )
        _persist_action(db, row=row, action="validate_account", result=result)
        return result
    except BuchhaltungsButlerError as exc:
        result = _failure(action="validate_account", invoice_id=invoice_id, request=request, exc=exc)
        _persist_action(db, row=row, action="validate_account", result=result)
        return result


def action_upload(db: Session, *, invoice_id: UUID, dry_run: bool = True) -> SyncActionResult:
    row = get_invoice_by_id(db, invoice_id=invoice_id)
    if row is None:
        raise ValueError("invoice_not_found")
    try:
        _assert_bb_sync_allowed(row)
    except ValueError as exc:
        result = SyncActionResult(
            ok=False,
            action="upload",
            invoice_id=invoice_id,
            dry_run=dry_run,
            request={"endpoint": "receipts/upload", "dry_run": dry_run},
            derived=DerivedStatus(summary_de=str(exc)),
            error={"code": "invoice_not_correct", "message": str(exc)},
        )
        _persist_action(db, row=row, action="upload", result=result)
        return result
    client = BuchhaltungsButlerClient()
    try:
        request_summary, response = upload_invoice_to_bb(db, row=row, client=client, dry_run=dry_run)
        derived = DerivedStatus(
            summary_de="Dry-Run: Upload-Payload erzeugt, kein BB-Write."
            if dry_run
            else f"Upload erfolgreich, BB-ID {response.get('id_by_customer') if response else '—'}."
        )
        persisted: list[str] = []
        if not dry_run and response:
            external_id = str(response.get("id_by_customer") or "") or None
            row.bb_external_id = external_id
            row.bb_present = True
            row.bb_sync_status = "synced"
            row.bb_last_push_at = datetime.now(UTC)
            row.bb_last_error = None
            if external_id:
                derived.bb_external_id = external_id
            derived.bb_present = True
            persisted = ["bb_external_id", "bb_present", "bb_sync_status", "bb_last_push_at"]
        result = SyncActionResult(
            ok=True,
            action="upload",
            invoice_id=invoice_id,
            dry_run=dry_run,
            request=request_summary,
            response=response,
            derived=derived,
            persisted_fields=persisted,
        )
        _persist_action(db, row=row, action="upload", result=result)
        return result
    except (BuchhaltungsButlerError, ValueError) as exc:
        request = {"endpoint": "receipts/upload", "dry_run": dry_run}
        result = _failure(action="upload", invoice_id=invoice_id, request=request, exc=exc, dry_run=dry_run)
        if not dry_run:
            row.bb_sync_status = "error"
            row.bb_last_error = result.error.get("message") if result.error else str(exc)
            row.bb_last_push_at = datetime.now(UTC)
        _persist_action(db, row=row, action="upload", result=result)
        return result
