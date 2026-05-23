"""BuchhaltungsButler sync API routes (single-invoice actions only)."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.services.buchhaltungsbutler_sync import actions as bb_sync_actions


router = APIRouter(prefix="/buchhaltungsbutler-sync", tags=["buchhaltungsbutler-sync"])


class BbConfigUpdate(BaseModel):
    bb_posting_account: str | None = None


class UploadRequest(BaseModel):
    dry_run: bool = True


@router.get("/preflight")
def preflight(db: Session = Depends(get_db)) -> dict[str, Any]:
    return bb_sync_actions.preflight(db)


@router.get("/invoices")
def list_invoices(
    db: Session = Depends(get_db),
    mandant_id: UUID | None = None,
    invoice_month: str | None = None,
    sender_type: str | None = None,
    classification_status: str | None = Query(default="finalized"),
    bb_present: bool | None = None,
    bb_paid: bool | None = None,
    invoice_correct: bool | None = Query(default=True),
    limit: int = Query(default=200, ge=1, le=500),
) -> dict[str, Any]:
    items = bb_sync_actions.list_sync_invoices(
        db,
        mandant_id=mandant_id,
        invoice_month=invoice_month,
        sender_type=sender_type,
        classification_status=classification_status or None,
        bb_present=bb_present,
        bb_paid=bb_paid,
        invoice_correct=invoice_correct,
        limit=limit,
    )
    sample_prior_year = bb_sync_actions.find_prior_year_sample_invoice(db)
    if sample_prior_year:
        existing_ids = {str(item.get("id")) for item in items}
        if str(sample_prior_year.get("id")) not in existing_ids:
            items = [sample_prior_year, *items]
    return {"items": items, "count": len(items), "sample_prior_year": sample_prior_year}


@router.patch("/invoices/{invoice_id}/bb-config")
def update_bb_config(
    invoice_id: UUID,
    payload: BbConfigUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return bb_sync_actions.update_bb_config(
            db,
            invoice_id=invoice_id,
            bb_posting_account=payload.bb_posting_account,
        ).as_dict()
    except ValueError as exc:
        if str(exc) == "invoice_not_found":
            raise HTTPException(status_code=404, detail="Invoice not found") from exc
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/invoices/{invoice_id}/check-present")
def check_present(invoice_id: UUID, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return bb_sync_actions.action_check_present(db, invoice_id=invoice_id).as_dict()
    except ValueError as exc:
        if str(exc) == "invoice_not_found":
            raise HTTPException(status_code=404, detail="Invoice not found") from exc
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/invoices/{invoice_id}/pull-status")
def pull_status(invoice_id: UUID, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return bb_sync_actions.action_pull_status(db, invoice_id=invoice_id).as_dict()
    except ValueError as exc:
        if str(exc) == "invoice_not_found":
            raise HTTPException(status_code=404, detail="Invoice not found") from exc
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/invoices/{invoice_id}/validate-account")
def validate_account(invoice_id: UUID, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return bb_sync_actions.action_validate_account(db, invoice_id=invoice_id).as_dict()
    except ValueError as exc:
        if str(exc) == "invoice_not_found":
            raise HTTPException(status_code=404, detail="Invoice not found") from exc
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/invoices/{invoice_id}/upload")
def upload_invoice(
    invoice_id: UUID,
    payload: UploadRequest = UploadRequest(),
    dry_run: bool | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    effective_dry_run = payload.dry_run if dry_run is None else dry_run
    try:
        return bb_sync_actions.action_upload(
            db,
            invoice_id=invoice_id,
            dry_run=effective_dry_run,
        ).as_dict()
    except ValueError as exc:
        if str(exc) == "invoice_not_found":
            raise HTTPException(status_code=404, detail="Invoice not found") from exc
        raise HTTPException(status_code=400, detail=str(exc)) from exc
