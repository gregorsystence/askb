"""Finanzen API routes."""
from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.finanzen.entry import run_finanzen_action
from app.finanzen.payments.service import list_payment_posting_accounts
from app.models.user import User
from app.schemas.finanzen.finanzamt import (
    FinanzamtCaseCreate,
    FinanzamtCaseRead,
    FinanzamtCaseUpdate,
    FinanzamtContactCreate,
    FinanzamtContactRead,
    FinanzamtContactUpdate,
    FinanzamtCreate,
    FinanzamtDocumentCreate,
    FinanzamtDocumentRead,
    FinanzamtRead,
    FinanzamtUpdate,
)
from app.schemas.finanzen.payments import (
    PaymentBbStatusResponse,
    PaymentCommitBatchResponse,
    PaymentCsvLinkRequest,
    PaymentCsvReferenceRead,
    PaymentListResponse,
    PaymentQueueErrorItem,
    PaymentQueueStatsResponse,
    PaymentReclassifyBatchRequest,
    PaymentRunLiveLogRead,
    PaymentRunProgressRead,
    PaymentRunRead,
    PaymentRunStartRequest,
    PaymentRunStartResponse,
    PaymentStageItemRead,
    PaymentStageItemsListResponse,
    PaymentStageItemUpdate,
)

router = APIRouter(prefix="/finanzen", tags=["finanzen"])


@router.get("/payments", response_model=PaymentListResponse)
def list_payments(
    date_from: date | None = None,
    date_to: date | None = None,
    entity_kind: str | None = None,
    entity_id: UUID | None = None,
    direction: str | None = None,
    matching_status: str | None = None,
    mandant_id: UUID | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> PaymentListResponse:
    result = run_finanzen_action(
        "payments.list",
        {
            "date_from": date_from,
            "date_to": date_to,
            "entity_kind": entity_kind,
            "entity_id": str(entity_id) if entity_id else None,
            "direction": direction,
            "matching_status": matching_status,
            "mandant_id": str(mandant_id) if mandant_id else None,
            "page": page,
            "page_size": page_size,
        },
        db,
    )
    return PaymentListResponse.model_validate(result)


@router.delete("/payments/{payment_id}")
def delete_committed_payment(
    payment_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    try:
        return run_finanzen_action("payments.delete_committed", {"payment_id": payment_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="payment_not_found") from None


@router.post("/payments/runs/start", response_model=PaymentRunStartResponse)
def start_payment_run(
    payload: PaymentRunStartRequest | None = None,
    mandant_id: UUID | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> PaymentRunStartResponse:
    body = payload or PaymentRunStartRequest(mandant_id=mandant_id)
    try:
        result = run_finanzen_action(
            "payments.start_run",
            {
                "mandant_id": body.mandant_id,
                "date_from": body.date_from,
                "date_to": body.date_to,
                "direction": body.direction,
                "top": body.top,
            },
            db,
        )
    except LookupError as exc:
        code = str(exc)
        if code == "queue_empty":
            raise HTTPException(status_code=422, detail="queue_empty") from None
        raise HTTPException(status_code=409, detail=code) from None
    return PaymentRunStartResponse.model_validate(result)


@router.get("/payments/bb-status", response_model=PaymentBbStatusResponse)
def payments_bb_status(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> PaymentBbStatusResponse:
    return run_finanzen_action("payments.bb_status", {}, db)


@router.get("/payments/queue-stats", response_model=PaymentQueueStatsResponse)
def payment_queue_stats(
    mandant_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    direction: str | None = None,
    preview_limit: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> PaymentQueueStatsResponse:
    result = run_finanzen_action(
        "payments.queue_stats",
        {
            "mandant_id": mandant_id,
            "date_from": date_from,
            "date_to": date_to,
            "direction": direction,
            "preview_limit": preview_limit,
        },
        db,
    )
    return PaymentQueueStatsResponse.model_validate(result)


@router.get("/payments/queue-errors", response_model=list[PaymentQueueErrorItem])
def payment_queue_errors(
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[PaymentQueueErrorItem]:
    result = run_finanzen_action("payments.queue_errors", {"limit": limit}, db)
    return [PaymentQueueErrorItem.model_validate(r) for r in result]


@router.post("/payments/csv-reference/rematch-unmatched")
def payment_csv_rematch_unmatched(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    return run_finanzen_action("payments.rematch_csv", {}, db)


@router.get("/payments/posting-accounts")
def list_payment_posting_accounts_route(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict]:
    return list_payment_posting_accounts(db)


@router.get("/payments/stage-items", response_model=PaymentStageItemsListResponse)
def list_payment_stage_items(
    run_id: UUID | None = None,
    limit: int = Query(150, ge=1, le=150),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> PaymentStageItemsListResponse:
    result = run_finanzen_action("payments.list_stage_items", {"run_id": run_id, "limit": limit}, db)
    return PaymentStageItemsListResponse.model_validate(result)


@router.post("/payments/queue/requeue-staged")
def requeue_staged(
    limit: int = Query(500, ge=1, le=5000),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    return run_finanzen_action("payments.requeue_staged", {"limit": limit}, db)


@router.get("/payments/csv-reference/candidates", response_model=list[PaymentCsvReferenceRead])
def payment_csv_candidates(
    queue_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[PaymentCsvReferenceRead]:
    try:
        result = run_finanzen_action("payments.csv_candidates", {"queue_id": queue_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="queue_not_found") from None
    return [PaymentCsvReferenceRead.model_validate(r) for r in result]


@router.post("/payments/csv-reference/link", response_model=PaymentCsvReferenceRead)
def payment_csv_link(
    payload: PaymentCsvLinkRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> PaymentCsvReferenceRead:
    try:
        result = run_finanzen_action(
            "payments.link_csv",
            {"reference_id": payload.reference_id, "queue_id": payload.queue_id},
            db,
        )
    except LookupError as exc:
        code = str(exc)
        if code == "not_found":
            raise HTTPException(status_code=404, detail=code) from None
        if code == "csv_already_linked":
            raise HTTPException(status_code=409, detail=code) from None
        raise HTTPException(status_code=400, detail=code) from None
    return PaymentCsvReferenceRead.model_validate(result)


@router.get("/payments/runs/active")
def list_active_payment_runs(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    return run_finanzen_action("payments.list_active_runs", {}, db)


@router.get("/payments/runs/reconnect-candidate")
def payment_reconnect_candidate(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    return run_finanzen_action("payments.reconnect_candidate", {}, db)


@router.post("/payments/runs/cancel-running")
def cancel_running_payment_runs(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    return run_finanzen_action("payments.cancel_running_runs", {}, db)


@router.get("/payments/runs/{run_id}", response_model=PaymentRunRead)
def get_payment_run(
    run_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> PaymentRunRead:
    try:
        return run_finanzen_action("payments.get_run", {"run_id": run_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="run_not_found") from None


@router.get("/payments/runs/{run_id}/progress", response_model=PaymentRunProgressRead)
def payment_run_progress(
    run_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> PaymentRunProgressRead:
    try:
        return run_finanzen_action("payments.run_progress", {"run_id": run_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="run_not_found") from None


@router.post("/payments/runs/{run_id}/pause")
def pause_payment_run(run_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> dict:
    try:
        return run_finanzen_action("payments.pause_run", {"run_id": run_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="run_not_found") from None


@router.post("/payments/runs/{run_id}/resume")
def resume_payment_run(run_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> dict:
    try:
        return run_finanzen_action("payments.resume_run", {"run_id": run_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="run_not_found") from None


@router.post("/payments/runs/{run_id}/cancel")
def cancel_payment_run(run_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> dict:
    try:
        return run_finanzen_action("payments.cancel_run", {"run_id": run_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="run_not_found") from None


@router.get("/payments/stage-items/{item_id}/classification-bundle")
def payment_classification_bundle(
    item_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    try:
        return run_finanzen_action("payments.classification_bundle", {"item_id": item_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="stage_item_not_found") from None


@router.patch("/payments/stage-items/{item_id}", response_model=PaymentStageItemRead)
def patch_payment_stage_item(
    item_id: UUID,
    payload: PaymentStageItemUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> PaymentStageItemRead:
    try:
        return run_finanzen_action(
            "payments.update_stage_item",
            {"item_id": item_id, "payload": payload.model_dump(exclude_unset=True)},
            db,
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="stage_item_not_found") from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("/payments/stage-items/{item_id}/reclassify", response_model=PaymentStageItemRead)
def reclassify_payment_stage_item_route(
    item_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> PaymentStageItemRead:
    try:
        return run_finanzen_action("payments.reclassify_stage_item", {"item_id": item_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="stage_item_not_found") from None


@router.post("/payments/reclassify-batch")
def reclassify_payment_batch_route(
    payload: PaymentReclassifyBatchRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    return run_finanzen_action("payments.reclassify_batch", {"item_ids": payload.item_ids}, db)


@router.post("/payments/runs/{run_id}/reclassify-all")
def reclassify_payment_run_route(
    run_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    try:
        return run_finanzen_action("payments.reclassify_run", {"run_id": run_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="run_not_found") from None


@router.get("/payments/runs/{run_id}/live-log", response_model=PaymentRunLiveLogRead)
def payment_run_live_log(
    run_id: UUID,
    limit: int = Query(150, ge=1, le=150),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> PaymentRunLiveLogRead:
    try:
        return run_finanzen_action("payments.live_log", {"run_id": run_id, "limit": limit}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="run_not_found") from None


@router.post("/payments/runs/{run_id}/commit-batch", response_model=PaymentCommitBatchResponse)
def commit_payment_batch(
    run_id: UUID,
    item_ids: list[UUID] | None = Body(default=None),
    dry_run: bool = Query(False),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> PaymentCommitBatchResponse:
    try:
        result = run_finanzen_action(
            "payments.commit_batch",
            {"run_id": run_id, "item_ids": item_ids or [], "dry_run": dry_run},
            db,
        )
        return PaymentCommitBatchResponse.model_validate(result)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise HTTPException(status_code=422, detail=f"commit_failed: {exc}") from exc


@router.post("/payments/sync-bb")
def sync_bb_payments(
    dry_run: bool = False,
    date_from: str | None = None,
    full_backfill: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    return run_finanzen_action(
        "payments.sync_bb",
        {"dry_run": dry_run, "date_from": date_from, "full_backfill": full_backfill},
        db,
    )


@router.get("/finanzamt/offices", response_model=list[FinanzamtRead])
def finanzamt_list_offices(
    mandant_id: UUID | None = None,
    q: str | None = None,
    sort: str = "name_asc",
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[FinanzamtRead]:
    return run_finanzen_action(
        "finanzamt.list_offices",
        {"mandant_id": mandant_id, "q": q, "sort": sort},
        db,
    )


@router.post("/finanzamt/offices", response_model=FinanzamtRead, status_code=201)
def finanzamt_create_office(
    payload: FinanzamtCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> FinanzamtRead:
    try:
        return run_finanzen_action("finanzamt.create_office", {"payload": payload}, db)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.put("/finanzamt/offices/{office_id}", response_model=FinanzamtRead)
def finanzamt_update_office(
    office_id: UUID,
    payload: FinanzamtUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> FinanzamtRead:
    try:
        return run_finanzen_action(
            "finanzamt.update_office",
            {"office_id": office_id, "payload": payload},
            db,
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="finanzamt_not_found") from None


@router.delete("/finanzamt/offices/{office_id}", status_code=204)
def finanzamt_delete_office(
    office_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> None:
    try:
        run_finanzen_action("finanzamt.delete_office", {"office_id": office_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="finanzamt_not_found") from None


@router.get("/finanzamt/contacts", response_model=list[FinanzamtContactRead])
def finanzamt_list_contacts(
    mandant_id: UUID | None = None,
    finanzamt_id: UUID | None = None,
    q: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[FinanzamtContactRead]:
    return run_finanzen_action(
        "finanzamt.list_contacts",
        {"mandant_id": mandant_id, "finanzamt_id": finanzamt_id, "q": q},
        db,
    )


@router.post("/finanzamt/contacts", response_model=FinanzamtContactRead, status_code=201)
def finanzamt_create_contact(
    payload: FinanzamtContactCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> FinanzamtContactRead:
    try:
        return run_finanzen_action("finanzamt.create_contact", {"payload": payload}, db)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.put("/finanzamt/contacts/{contact_id}", response_model=FinanzamtContactRead)
def finanzamt_update_contact(
    contact_id: UUID,
    payload: FinanzamtContactUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> FinanzamtContactRead:
    try:
        return run_finanzen_action(
            "finanzamt.update_contact",
            {"contact_id": contact_id, "payload": payload},
            db,
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="contact_not_found") from None


@router.delete("/finanzamt/contacts/{contact_id}", status_code=204)
def finanzamt_delete_contact(
    contact_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> None:
    try:
        run_finanzen_action("finanzamt.delete_contact", {"contact_id": contact_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="contact_not_found") from None


@router.patch("/finanzamt/contacts/{contact_id}", response_model=FinanzamtContactRead, include_in_schema=False)
def finanzamt_patch_contact_legacy(
    contact_id: UUID,
    payload: FinanzamtContactUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> FinanzamtContactRead:
    return finanzamt_update_contact(contact_id, payload, db, _)


@router.get("/finanzamt/documents", response_model=list[FinanzamtDocumentRead])
def finanzamt_list_documents(
    mandant_id: UUID | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[FinanzamtDocumentRead]:
    return run_finanzen_action("finanzamt.list_documents", {"mandant_id": mandant_id}, db)


@router.post("/finanzamt/documents", response_model=FinanzamtDocumentRead, status_code=201)
def finanzamt_create_document(
    payload: FinanzamtDocumentCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> FinanzamtDocumentRead:
    return run_finanzen_action("finanzamt.create_document", {"payload": payload}, db)


@router.get("/finanzamt/cases", response_model=list[FinanzamtCaseRead])
def finanzamt_list_cases(
    mandant_id: UUID | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[FinanzamtCaseRead]:
    return run_finanzen_action("finanzamt.list_cases", {"mandant_id": mandant_id}, db)


@router.post("/finanzamt/cases", response_model=FinanzamtCaseRead, status_code=201)
def finanzamt_create_case(
    payload: FinanzamtCaseCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> FinanzamtCaseRead:
    return run_finanzen_action("finanzamt.create_case", {"payload": payload}, db)


@router.patch("/finanzamt/cases/{case_id}", response_model=FinanzamtCaseRead)
def finanzamt_update_case(
    case_id: UUID,
    payload: FinanzamtCaseUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> FinanzamtCaseRead:
    try:
        return run_finanzen_action(
            "finanzamt.update_case",
            {"case_id": case_id, "payload": payload},
            db,
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="case_not_found") from None


@router.get("/abrechnungslaeufe")
def list_abrechnungslaeufe(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    return run_finanzen_action("abrechnungslaeufe.list", {}, db)


@router.post("/bb-invoices/runs/start")
def start_bb_invoice_run(
    action: str = Body(...),
    dry_run: bool = Body(True),
    filters: dict | None = Body(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    try:
        return run_finanzen_action(
            "bb_invoices.start_run",
            {"action": action, "dry_run": dry_run, "filters": filters or {}},
            db,
        )
    except LookupError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.get("/bb-invoices/runs/{run_id}/live-log")
def bb_invoice_run_live_log(
    run_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    try:
        return run_finanzen_action("bb_invoices.live_log", {"run_id": run_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="run_not_found") from None


@router.post("/bb-invoices/runs/{run_id}/pause")
def pause_bb_invoice_run(run_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> dict:
    try:
        return run_finanzen_action("bb_invoices.pause_run", {"run_id": run_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="run_not_found") from None


@router.post("/bb-invoices/runs/{run_id}/resume")
def resume_bb_invoice_run(run_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> dict:
    try:
        return run_finanzen_action("bb_invoices.resume_run", {"run_id": run_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="run_not_found") from None


@router.post("/bb-invoices/runs/{run_id}/cancel")
def cancel_bb_invoice_run(run_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> dict:
    try:
        return run_finanzen_action("bb_invoices.cancel_run", {"run_id": run_id}, db)
    except LookupError:
        raise HTTPException(status_code=404, detail="run_not_found") from None
