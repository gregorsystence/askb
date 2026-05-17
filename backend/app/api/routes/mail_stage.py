"""Mail Stage-1 alias endpoints (same behavior as email-stage)."""
from __future__ import annotations

import json
import mimetypes
import threading
from pathlib import Path
from datetime import datetime, timezone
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
    EmailStageAttachmentAnalyzeRequest,
    EmailStageAttachmentAnalyzeResponse,
    EmailStageBatchConfirmRequest,
    EmailStageBatchConfirmResponse,
    EmailStageBatchCommitRequest,
    EmailStageBatchCommitResponse,
    EmailStageBulkReclassificationRequest,
    EmailStageBulkReclassificationResponse,
    EmailStageSoftResetRequest,
    EmailStageSoftResetResponse,
    EmailStageTrackingResponse,
    EmailStageAttachmentRepairRequest,
    EmailStageAttachmentRepairResponse,
    EmailStageCronStatePatchRequest,
    EmailStageCronStateRead,
    EmailStageKpiResponse,
    EmailStageCancelRunningRunsRequest,
    EmailStageCancelRunningRunsResponse,
    EmailStageConfirmRequest,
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
    EmailStageRunProgressResponse,
    EmailStageRunLiveLogResponse,
    EmailStageRunStartRequest,
    EmailStageScanRequest,
    EmailStageScanResponse,
    EmailStageResearchResponse,
    MailboxFolderListResponse,
    MailboxFolderRead,
    MailboxMessageListResponse,
    MailboxMessageRead,
    MailboxThreadDetailResponse,
    MailboxThreadListResponse,
    MailboxThreadRead,
    MailArchiveListResponse,
    MailArchiveItemRead,
    EmailStageLiveReadTestResponse,
)
from app.services.email_stage import (
    analyze_stage_attachment,
    apply_stage_item_action,
    batch_confirm_stage_items,
    batch_commit_stage_items,
    build_stage_kpis,
    build_reconciliation,
    get_cron_state,
    patch_cron_state,
    process_pending_attachment_enrichment,
    repair_stage_items_missing_attachments,
    run_bulk_reclassification,
    soft_reset_stage_items,
    build_stage_tracking,
    build_stage_item_research,
    create_stage_run,
    get_stage_run,
    build_run_progress,
    build_run_live_log,
    build_attachment_invoice_preview,
    build_attachment_document_preview,
    cancel_running_runs,
    get_latest_running_run,
    list_running_runs,
    list_stage_action_events,
    list_stage_attachments,
    list_stage_items,
    list_mail_archive,
    list_mailbox_folders,
    list_mailbox_messages,
    list_mailbox_threads,
    get_mailbox_thread_detail,
    preflight_mailbox,
    reset_staged_items_for_mailbox,
    run_mailbox_live_read_test,
    run_stage_ingestion_full,
    scan_mailbox_stage1,
    confirm_stage_item,
    upsert_invoice_for_stage_attachment,
    update_run_status,
    update_stage_item,
    get_timesheet_domain_concept,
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
    except Exception as exc:
        try:
            run = db.get(MailStageRun, run_id)
            if run is not None and run.status not in {"done", "cancelled"}:
                run.status = "failed"
                run.last_error = f"background_crash: {str(exc)[:1800]}"
                run.finished_at = datetime.now(timezone.utc)
                db.commit()
        except Exception:
            db.rollback()
    finally:
        db.close()


def _enrich_stage_background(mailbox: str) -> None:
    db = SessionLocal()
    try:
        process_pending_attachment_enrichment(db, mailbox=mailbox, limit=500)
    finally:
        db.close()


def _spawn_stage_background_workers(*, run_id: UUID, top: int, mailbox: str) -> None:
    ingest_thread = threading.Thread(
        target=_run_stage_background,
        args=(run_id, int(top)),
        daemon=True,
        name=f"stage-ingest-{run_id}",
    )
    enrich_thread = threading.Thread(
        target=_enrich_stage_background,
        args=(mailbox,),
        daemon=True,
        name=f"stage-enrich-{run_id}",
    )
    ingest_thread.start()
    enrich_thread.start()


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


@router.get("/live-read-test", response_model=EmailStageLiveReadTestResponse, summary="Run live mailbox read-speed test")
def live_read_test(
    top: int = 25,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageLiveReadTestResponse:
    del db
    mailbox = _default_mailbox()
    try:
        out = run_mailbox_live_read_test(mailbox, top=max(1, min(int(top), 100)))
    except GraphMailError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStageLiveReadTestResponse(**out)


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
    del bg
    mailbox = _default_mailbox()
    cancel_running_runs(db, mailbox=mailbox, stale_only=True, reason="stale_no_progress")
    still_running = list_running_runs(db, mailbox=mailbox)
    if still_running:
        raise HTTPException(
            status_code=409,
            detail="Es läuft bereits ein Stage-Run. Bitte zuerst 'hängende Runs beenden' oder den aktiven Run pausieren/abbrechen.",
        )
    if payload.reset_stage:
        reset_staged_items_for_mailbox(db, mailbox=mailbox)
    run = create_stage_run(db, mailbox=mailbox, mode=payload.mode)
    run = update_run_status(db, run_id=run.id, status="running")
    _spawn_stage_background_workers(run_id=run.id, top=int(payload.top), mailbox=mailbox)
    return EmailStageRunRead.model_validate(run)


@router.get("/runs/active", response_model=EmailStageRunRead, summary="Get active running run")
def active_run(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunRead:
    mailbox = _default_mailbox()
    run = get_latest_running_run(db, mailbox=mailbox)
    if run is None:
        raise HTTPException(status_code=404, detail="No active run")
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


@router.get("/runs/{run_id}/progress", response_model=EmailStageRunProgressResponse, summary="Get detailed async run progress")
def run_progress(
    run_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunProgressResponse:
    try:
        payload = build_run_progress(db, run_id=run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return EmailStageRunProgressResponse(**payload)


@router.get("/runs/{run_id}/live-log", response_model=EmailStageRunLiveLogResponse, summary="Get per-mail live reader log")
def run_live_log(
    run_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunLiveLogResponse:
    try:
        get_stage_run(db, run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    payload = build_run_live_log(run_id=run_id)
    return EmailStageRunLiveLogResponse(**payload)


@router.post("/runs/{run_id}/pause", response_model=EmailStageRunRead, summary="Pause run")
def pause_run(
    run_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunRead:
    try:
        run = update_run_status(db, run_id=run_id, status="paused")
    except ValueError as exc:
        detail = str(exc)
        if detail.startswith("invoice_validation_error::"):
            field_blob = detail.split("::", 1)[1]
            try:
                field_errors = json.loads(field_blob)
            except Exception:
                field_errors = {"_error": "invalid_validation_payload"}
            raise HTTPException(status_code=400, detail={"code": "invoice_validation_error", "fields": field_errors}) from exc
        raise HTTPException(status_code=400, detail=detail) from exc
    return EmailStageRunRead.model_validate(run)


@router.post("/runs/{run_id}/resume", response_model=EmailStageRunRead, summary="Resume run")
def resume_run(
    run_id: UUID,
    bg: BackgroundTasks,
    top: int = 50,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunRead:
    del bg
    try:
        run = update_run_status(db, run_id=run_id, status="running")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _spawn_stage_background_workers(
        run_id=run.id,
        top=int(max(1, min(top, 200))),
        mailbox=run.mailbox,
    )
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


@router.post("/runs/cancel-running", response_model=EmailStageCancelRunningRunsResponse, summary="Cancel running stage runs (optionally stale-only)")
def cancel_running(
    payload: EmailStageCancelRunningRunsRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageCancelRunningRunsResponse:
    mailbox = _default_mailbox()
    out = cancel_running_runs(
        db,
        mailbox=mailbox,
        stale_only=payload.stale_only,
        stale_after_seconds=payload.stale_after_seconds or 90,
        reason="stale_no_progress" if payload.stale_only else "manual_bulk_cancel",
    )
    return EmailStageCancelRunningRunsResponse(**out)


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


@router.get("/archive", response_model=MailArchiveListResponse, summary="List archived/committed emails")
def list_archive(
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    processing_state: str | None = None,
    run_id: UUID | None = None,
    limit: int = 200,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MailArchiveListResponse:
    rows = list_mail_archive(
        db,
        q=q,
        classification_type=classification_type,
        entity_kind=entity_kind,
        processing_state=processing_state,
        run_id=run_id,
        limit=limit,
    )
    return MailArchiveListResponse(total=len(rows), items=[MailArchiveItemRead.model_validate(r) for r in rows])


@router.get("/mailbox/folders", response_model=MailboxFolderListResponse, summary="List mailbox folders for classified view")
def mailbox_folders(
    mailbox: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MailboxFolderListResponse:
    target_mailbox = (mailbox or _default_mailbox()).strip()
    rows = list_mailbox_folders(db, mailbox=target_mailbox)
    return MailboxFolderListResponse(total=len(rows), items=[MailboxFolderRead.model_validate(r) for r in rows])


@router.get("/mailbox/messages", response_model=MailboxMessageListResponse, summary="List mailbox messages")
def mailbox_messages(
    mailbox: str | None = None,
    folder_id: str | None = None,
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 200,
    offset: int = 0,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MailboxMessageListResponse:
    target_mailbox = (mailbox or _default_mailbox()).strip()
    rows = list_mailbox_messages(
        db,
        mailbox=target_mailbox,
        folder_id=folder_id,
        q=q,
        classification_type=classification_type,
        entity_kind=entity_kind,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )
    return MailboxMessageListResponse(total=len(rows), items=[MailboxMessageRead.model_validate(r) for r in rows])


@router.get("/mailbox/threads", response_model=MailboxThreadListResponse, summary="List mailbox threads")
def mailbox_threads(
    mailbox: str | None = None,
    folder_id: str | None = None,
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    limit: int = 200,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MailboxThreadListResponse:
    target_mailbox = (mailbox or _default_mailbox()).strip()
    rows = list_mailbox_threads(
        db,
        mailbox=target_mailbox,
        folder_id=folder_id,
        q=q,
        classification_type=classification_type,
        entity_kind=entity_kind,
        limit=limit,
    )
    return MailboxThreadListResponse(total=len(rows), items=[MailboxThreadRead.model_validate(r) for r in rows])


@router.get("/mailbox/threads/{thread_key}", response_model=MailboxThreadDetailResponse, summary="Get mailbox thread detail")
def mailbox_thread_detail(
    thread_key: str,
    mailbox: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MailboxThreadDetailResponse:
    target_mailbox = (mailbox or _default_mailbox()).strip()
    try:
        thread, messages = get_mailbox_thread_detail(db, thread_key=thread_key, mailbox=target_mailbox)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return MailboxThreadDetailResponse(
        thread=MailboxThreadRead.model_validate(thread),
        messages=[MailboxMessageRead.model_validate(r) for r in messages],
    )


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
    out: list[EmailStageAttachmentRead] = []
    for r in rows:
        payload = EmailStageAttachmentRead.model_validate(r).model_dump()
        features = r.extracted_features or {}
        flags = list(features.get("analysis_flags") or [])
        payload["translation_text_de"] = features.get("translation_text_de")
        payload["is_broken"] = ("file_missing_broken" in flags) or (not Path(r.storage_path).exists())
        payload["analysis_flags"] = flags
        payload["analysis_status"] = "error" if any(str(f).startswith("analyze_failed:") for f in flags) else (
            "ready" if r.ocr_status == "done" else ("processing" if r.ocr_status == "processing" else "pending")
        )
        payload["analysis_error"] = next(
            (str(f).split(":", 1)[1] for f in flags if str(f).startswith("analyze_failed:")),
            None,
        )
        invoice_preview = build_attachment_invoice_preview(item, r)
        payload["invoice_prefill"] = invoice_preview.get("prefill")
        payload["invoice_field_meta"] = invoice_preview.get("field_meta") or {}
        payload["invoice_fillable_fields"] = invoice_preview.get("fillable_fields") or []
        payload["invoice_fillable_count"] = int(invoice_preview.get("fillable_count") or 0)
        payload["invoice_fillable_total"] = int(invoice_preview.get("fillable_total") or 0)
        payload["language_detected"] = invoice_preview.get("language_detected") or features.get("language_detected")
        payload["doc_type_confidence"] = (
            float(invoice_preview.get("doc_type_confidence"))
            if invoice_preview.get("doc_type_confidence") is not None
            else (float(features.get("doc_type_confidence")) if features.get("doc_type_confidence") is not None else None)
        )
        payload["required_missing"] = list(invoice_preview.get("required_missing") or [])
        payload["validation_flags"] = list(invoice_preview.get("validation_flags") or [])
        document_preview = build_attachment_document_preview(item, r)
        payload["document_prefill"] = document_preview.get("prefill")
        payload["document_fillable_fields"] = document_preview.get("fillable_fields") or []
        payload["document_fillable_count"] = int(document_preview.get("fillable_count") or 0)
        payload["document_fillable_total"] = int(document_preview.get("fillable_total") or 0)
        if not payload["required_missing"]:
            payload["required_missing"] = list(document_preview.get("required_missing") or [])
        if not payload["validation_flags"]:
            payload["validation_flags"] = list(document_preview.get("validation_flags") or [])
        out.append(EmailStageAttachmentRead(**payload))
    return out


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


@router.post("/items/{item_id}/confirm", response_model=EmailStageActionResponse, summary="One-click confirm staged item")
def confirm_item(
    item_id: UUID,
    payload: EmailStageConfirmRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageActionResponse:
    try:
        item, event = confirm_stage_item(
            db,
            item_id=item_id,
            only_ready=payload.only_ready,
            min_matching_score=payload.min_matching_score,
            allow_manual_without_ocr=payload.allow_manual_without_ocr,
        )
    except ValueError as exc:
        code = str(exc)
        detail: dict[str, str | list[str]] = {"code": code}
        if code.startswith("classification_required_fields_missing:"):
            missing = [x for x in code.split(":", 1)[1].split(",") if x]
            detail["message"] = "Pflichtfelder fehlen fuer die Klassifizierung."
            detail["missing_fields"] = missing
        elif code.startswith("classification_validation_flags:"):
            flags = [x for x in code.split(":", 1)[1].split(",") if x]
            detail["message"] = "Klassifizierung enthaelt Validierungswarnungen."
            detail["validation_flags"] = flags
        elif code == "ocr_not_ready":
            detail["message"] = "OCR ist noch nicht abgeschlossen."
        elif code == "prematch_entity_missing":
            detail["message"] = "Kein Entity-Match ausgewaehlt."
        elif code == "classification_not_ready":
            detail["message"] = "Dokumenttyp ist noch nicht commit-bereit."
        elif code.startswith("matching_score_below_threshold"):
            detail["message"] = "Matching-Score liegt unter dem geforderten Schwellwert."
            payload = code.split(":", 1)[1] if ":" in code else ""
            parts = dict(
                p.split("=", 1)
                for p in payload.split(",")
                if "=" in p
            )
            actual_raw = parts.get("actual")
            required_raw = parts.get("required")
            try:
                if actual_raw is not None:
                    detail["actual_score"] = float(actual_raw)
                if required_raw is not None:
                    detail["required_score"] = float(required_raw)
            except ValueError:
                pass
        elif code == "item_not_staged":
            detail["message"] = "Eintrag ist nicht mehr im Stage-Status."
        else:
            detail["message"] = code
        raise HTTPException(status_code=400, detail=detail) from exc
    return EmailStageActionResponse(
        ok=True,
        item=EmailStageItemRead.model_validate(item),
        event=EmailStageActionEventRead.model_validate(event),
    )


@router.post("/items/confirm-batch", response_model=EmailStageBatchConfirmResponse, summary="Confirm selected stage items in small batches")
def confirm_batch(
    payload: EmailStageBatchConfirmRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageBatchConfirmResponse:
    out = batch_confirm_stage_items(
        db,
        item_ids=payload.item_ids,
        batch_size=payload.batch_size,
        only_ready=payload.only_ready,
        min_matching_score=payload.min_matching_score,
        allow_manual_without_ocr=payload.allow_manual_without_ocr,
    )
    return EmailStageBatchConfirmResponse(ok=True, **out)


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


@router.post("/attachments/{attachment_id}/analyze", response_model=EmailStageAttachmentAnalyzeResponse, summary="Analyze single attachment (OCR/translation/hints)")
def analyze_attachment(
    attachment_id: UUID,
    payload: EmailStageAttachmentAnalyzeRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageAttachmentAnalyzeResponse:
    try:
        out = analyze_stage_attachment(
            db,
            attachment_id=attachment_id,
            force=payload.force,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStageAttachmentAnalyzeResponse(**out)


@router.post("/reclassification/run", response_model=EmailStageBulkReclassificationResponse, summary="Run bulk OCR+reclassification for stage attachments")
def run_reclassification(
    payload: EmailStageBulkReclassificationRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageBulkReclassificationResponse:
    out = run_bulk_reclassification(
        db,
        limit=payload.limit,
        only_staged=payload.only_staged,
        full_scan=payload.full_scan,
    )
    return EmailStageBulkReclassificationResponse(**out)


@router.post("/reset-soft", response_model=EmailStageSoftResetResponse, summary="Soft reset staged/archive items for full reclassification")
def reset_soft(
    payload: EmailStageSoftResetRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageSoftResetResponse:
    out = soft_reset_stage_items(
        db,
        include_archived=payload.include_archived,
        requeue_ocr_failed=payload.requeue_ocr_failed,
    )
    return EmailStageSoftResetResponse(**out)


@router.get("/tracking", response_model=EmailStageTrackingResponse, summary="Tracking counters for stage diagnostics")
def tracking(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageTrackingResponse:
    return EmailStageTrackingResponse(**build_stage_tracking(db))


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


@router.put("/attachments/{attachment_id}/invoice", summary="Upsert invoice metadata for staged attachment")
def upsert_attachment_invoice(
    attachment_id: UUID,
    payload: dict,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    try:
        return upsert_invoice_for_stage_attachment(
            db,
            attachment_id=attachment_id,
            payload=payload or {},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/reconciliation", response_model=EmailStageReconciliationResponse, summary="Compare Graph vs Stage counts")
def reconciliation(
    top: int = 200,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageReconciliationResponse:
    mailbox = _default_mailbox()
    return EmailStageReconciliationResponse(**build_reconciliation(db, mailbox=mailbox, top=top))


@router.get("/timesheet-domain-concept", summary="Timesheet domain concept proposal")
def timesheet_domain_concept(
    _: User = Depends(get_current_user),
) -> dict:
    return get_timesheet_domain_concept()
