"""Mail Stage-1 alias endpoints (same behavior as email-stage)."""
from __future__ import annotations

import mimetypes
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.db import SessionLocal, get_db
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.models.user import User
from app.schemas.email_stage import (
    EmailStageBatchCommitRequest,
    EmailStageBatchCommitResponse,
    EmailStageAttachmentRepairRequest,
    EmailStageAttachmentRepairResponse,
    EmailStageCronStatePatchRequest,
    EmailStageCronStateRead,
    EmailStageKpiResponse,
    EmailStageActionEventRead,
    EmailStageActionRequest,
    EmailStageActionResponse,
    EmailStageAttachmentRead,
    EmailStageItemPatchRequest,
    EmailStageItemRead,
    EmailStageListResponse,
    EmailStagePreflightResponse,
    EmailStageReconciliationResponse,
    EmailStageRunRead,
    EmailStageRunStartRequest,
    EmailStageScanRequest,
    EmailStageScanResponse,
    EmailStageResearchResponse,
)
from app.services.email_stage import (
    apply_stage_item_action,
    batch_commit_stage_items,
    build_stage_kpis,
    build_reconciliation,
    get_cron_state,
    patch_cron_state,
    process_pending_attachment_enrichment,
    repair_stage_items_missing_attachments,
    build_stage_item_research,
    create_stage_run,
    get_stage_run,
    list_stage_action_events,
    list_stage_attachments,
    list_stage_items,
    preflight_mailbox,
    run_stage_ingestion_full,
    scan_mailbox_stage1,
    update_run_status,
    update_stage_item,
)
from app.services.graph_mail import GraphMailError


settings = get_settings()
router = APIRouter(prefix="/mail-stage", tags=["mail-stage"])


def _default_mailbox() -> str:
    value = settings.ms_graph_mailbox_user or "kai@askb.eu"
    return str(value).strip() or "kai@askb.eu"


def _run_stage_background(run_id: UUID, top: int) -> None:
    db = SessionLocal()
    try:
        run_stage_ingestion_full(db, run_id=run_id, top=top)
    finally:
        db.close()


def _enrich_stage_background(mailbox: str) -> None:
    db = SessionLocal()
    try:
        process_pending_attachment_enrichment(db, mailbox=mailbox, limit=500)
    finally:
        db.close()


@router.post("/preflight", response_model=EmailStagePreflightResponse, summary="Check mailbox access")
def preflight(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStagePreflightResponse:
    del db
    mailbox = _default_mailbox()
    try:
        out = preflight_mailbox(mailbox)
    except GraphMailError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStagePreflightResponse(**out)


@router.post("/scan", response_model=EmailStageScanResponse, summary="Scan inbox for messages with attachments")
def scan(
    payload: EmailStageScanRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageScanResponse:
    mailbox = _default_mailbox()
    try:
        out = scan_mailbox_stage1(db, mailbox=mailbox, folder=payload.folder, top=payload.top)
    except GraphMailError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStageScanResponse(**out)


@router.post("/runs/start", response_model=EmailStageRunRead, summary="Start async full-ingestion run")
def start_run(
    payload: EmailStageRunStartRequest,
    bg: BackgroundTasks,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunRead:
    mailbox = _default_mailbox()
    run = create_stage_run(db, mailbox=mailbox, mode=payload.mode)
    run = update_run_status(db, run_id=run.id, status="running")
    bg.add_task(_run_stage_background, run.id, int(payload.top))
    bg.add_task(_enrich_stage_background, mailbox)
    return EmailStageRunRead.model_validate(run)


@router.get("/runs/{run_id}", response_model=EmailStageRunRead, summary="Get run status")
def run_status(
    run_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunRead:
    try:
        run = get_stage_run(db, run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return EmailStageRunRead.model_validate(run)


@router.post("/runs/{run_id}/pause", response_model=EmailStageRunRead, summary="Pause run")
def pause_run(
    run_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunRead:
    try:
        run = update_run_status(db, run_id=run_id, status="paused")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStageRunRead.model_validate(run)


@router.post("/runs/{run_id}/resume", response_model=EmailStageRunRead, summary="Resume run")
def resume_run(
    run_id: UUID,
    bg: BackgroundTasks,
    top: int = 100,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunRead:
    try:
        run = update_run_status(db, run_id=run_id, status="running")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    bg.add_task(_run_stage_background, run.id, int(max(1, min(top, 200))))
    return EmailStageRunRead.model_validate(run)


@router.post("/runs/{run_id}/cancel", response_model=EmailStageRunRead, summary="Cancel run")
def cancel_run(
    run_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunRead:
    try:
        run = update_run_status(db, run_id=run_id, status="cancelled")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStageRunRead.model_validate(run)


@router.get("/items", response_model=EmailStageListResponse, summary="List staged emails")
def list_items(
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    matching_status: str | None = None,
    source_folder_id: str | None = None,
    run_id: UUID | None = None,
    include_processed: bool = False,
    limit: int = 200,
    offset: int = 0,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageListResponse:
    rows = list_stage_items(
        db,
        q=q,
        classification_type=classification_type,
        entity_kind=entity_kind,
        matching_status=matching_status,
        source_folder_id=source_folder_id,
        run_id=run_id,
        include_processed=include_processed,
        limit=limit,
        offset=offset,
    )
    return EmailStageListResponse(total=len(rows), items=[EmailStageItemRead.model_validate(r) for r in rows])


@router.patch("/items/{item_id}", response_model=EmailStageItemRead, summary="Edit prematching/classification")
def patch_item(
    item_id: UUID,
    payload: EmailStageItemPatchRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageItemRead:
    try:
        row = update_stage_item(db, item_id=item_id, patch=payload.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStageItemRead.model_validate(row)


@router.get("/items/{item_id}/attachments", response_model=list[EmailStageAttachmentRead], summary="List staged attachments")
def list_attachments(
    item_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[EmailStageAttachmentRead]:
    item = db.execute(
        select(MailStageItem).where(
            MailStageItem.id == item_id,
            MailStageItem.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Stage item not found")
    rows = list_stage_attachments(db, item_id=item_id)
    return [EmailStageAttachmentRead.model_validate(r) for r in rows]


@router.get("/items/{item_id}/research", response_model=EmailStageResearchResponse, summary="Cross research for stage item")
def cross_research(
    item_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageResearchResponse:
    try:
        payload = build_stage_item_research(db, item_id=item_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return EmailStageResearchResponse(**payload)


@router.get("/items/{item_id}/actions/events", response_model=list[EmailStageActionEventRead], summary="Action audit trail")
def action_events(
    item_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[EmailStageActionEventRead]:
    rows = list_stage_action_events(db, item_id=item_id)
    return [EmailStageActionEventRead.model_validate(r) for r in rows]


@router.post("/items/{item_id}/actions", response_model=EmailStageActionResponse, summary="Apply takeover action")
def apply_action(
    item_id: UUID,
    payload: EmailStageActionRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageActionResponse:
    try:
        item, event = apply_stage_item_action(
            db,
            item_id=item_id,
            action_type=payload.action_type,
            payload=payload.payload,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStageActionResponse(
        ok=True,
        item=EmailStageItemRead.model_validate(item),
        event=EmailStageActionEventRead.model_validate(event),
    )


@router.post("/items/commit-batch", response_model=EmailStageBatchCommitResponse, summary="Commit stage items in small batches")
def commit_batch(
    payload: EmailStageBatchCommitRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageBatchCommitResponse:
    out = batch_commit_stage_items(
        db,
        item_ids=payload.item_ids,
        batch_size=payload.batch_size,
        only_ready=payload.only_ready,
    )
    return EmailStageBatchCommitResponse(ok=True, **out)


@router.post("/attachments/enrich", summary="Run pending OCR/feature enrichment")
def run_attachment_enrichment(
    limit: int = 500,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    return process_pending_attachment_enrichment(db, mailbox=_default_mailbox(), limit=limit)


@router.post("/attachments/repair-missing", response_model=EmailStageAttachmentRepairResponse, summary="Repair stage items with missing attachment rows")
def repair_missing_attachments(
    payload: EmailStageAttachmentRepairRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageAttachmentRepairResponse:
    out = repair_stage_items_missing_attachments(
        db,
        mailbox=_default_mailbox(),
        limit=payload.limit,
    )
    return EmailStageAttachmentRepairResponse(ok=True, **out)


@router.get("/cron/state", response_model=EmailStageCronStateRead, summary="Get cron/delta state")
def cron_state(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageCronStateRead:
    row = get_cron_state(db, mailbox=_default_mailbox())
    return EmailStageCronStateRead(
        mailbox=row.mailbox,
        cron_enabled=row.cron_enabled,
        cron_interval_minutes=row.cron_interval_minutes,
        next_run_at=row.next_run_at,
        last_seen_received_at=row.last_seen_received_at,
        last_run_started_at=row.last_run_started_at,
        last_run_finished_at=row.last_run_finished_at,
        last_run_status=row.last_run_status,
        last_run_error=row.last_run_error,
    )


@router.patch("/cron/state", response_model=EmailStageCronStateRead, summary="Patch cron/delta state")
def patch_cron(
    payload: EmailStageCronStatePatchRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageCronStateRead:
    row = patch_cron_state(
        db,
        mailbox=_default_mailbox(),
        cron_enabled=payload.cron_enabled,
        cron_interval_minutes=payload.cron_interval_minutes,
        next_run_at=payload.next_run_at,
    )
    return EmailStageCronStateRead(
        mailbox=row.mailbox,
        cron_enabled=row.cron_enabled,
        cron_interval_minutes=row.cron_interval_minutes,
        next_run_at=row.next_run_at,
        last_seen_received_at=row.last_seen_received_at,
        last_run_started_at=row.last_run_started_at,
        last_run_finished_at=row.last_run_finished_at,
        last_run_status=row.last_run_status,
        last_run_error=row.last_run_error,
    )


@router.get("/kpis", response_model=EmailStageKpiResponse, summary="Stage matching KPIs")
def kpis(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageKpiResponse:
    return EmailStageKpiResponse(**build_stage_kpis(db))


@router.get("/attachments/{attachment_id}/file", summary="Download/preview staged attachment")
def attachment_file(
    attachment_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> FileResponse:
    row = db.execute(
        select(MailStageAttachment).where(
            MailStageAttachment.id == attachment_id,
            MailStageAttachment.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Attachment not found")
    file_path = Path(row.storage_path)
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Attachment file missing on storage")
    media_type = row.mime_type or mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    return FileResponse(path=file_path, media_type=media_type, filename=row.attachment_name)


@router.get("/reconciliation", response_model=EmailStageReconciliationResponse, summary="Compare Graph vs Stage counts")
def reconciliation(
    top: int = 200,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageReconciliationResponse:
    mailbox = _default_mailbox()
    return EmailStageReconciliationResponse(**build_reconciliation(db, mailbox=mailbox, top=top))
