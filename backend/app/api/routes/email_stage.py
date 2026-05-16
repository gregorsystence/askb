"""Mail Stage-1 endpoints (mailbox list with attachments + editable prematching)."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.db import get_db
from app.models.mail_stage import MailStageItem
from app.models.user import User
from app.schemas.email_stage import (
    EmailStageAttachmentRead,
    EmailStageItemPatchRequest,
    EmailStageItemRead,
    EmailStageListResponse,
    EmailStagePreflightResponse,
    EmailStageScanRequest,
    EmailStageScanResponse,
)
from app.services.email_stage import (
    list_stage_attachments,
    list_stage_items,
    preflight_mailbox,
    scan_mailbox_stage1,
    update_stage_item,
)
from app.services.graph_mail import GraphMailError


settings = get_settings()
router = APIRouter(prefix="/email-stage", tags=["email-stage"])


def _default_mailbox() -> str:
    value = settings.ms_graph_mailbox_user or "kai@askb.eu"
    return str(value).strip() or "kai@askb.eu"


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


@router.get("/items", response_model=EmailStageListResponse, summary="List staged emails")
def list_items(
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    matching_status: str | None = None,
    limit: int = 200,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageListResponse:
    rows = list_stage_items(
        db,
        q=q,
        classification_type=classification_type,
        entity_kind=entity_kind,
        matching_status=matching_status,
        limit=limit,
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
