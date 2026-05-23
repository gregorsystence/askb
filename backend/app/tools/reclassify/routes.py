"""Reclassification REST routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.user import User
from app.tools.reclassify.orchestrator import run_reclassification, run_reclassification_batch
from app.tools.reclassify.schemas import (
    ReclassificationBatchRequest,
    ReclassificationBatchResponse,
    ReclassificationRequest,
    ReclassificationResponse,
)

router = APIRouter(prefix="/reclassify", tags=["reclassify"])


@router.post("/preview", response_model=ReclassificationResponse)
def reclassify_preview(
    payload: ReclassificationRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ReclassificationResponse:
    try:
        return run_reclassification(db, request=payload, mode="preview", user_id=user.id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/apply", response_model=ReclassificationResponse)
def reclassify_apply(
    payload: ReclassificationRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ReclassificationResponse:
    try:
        return run_reclassification(db, request=payload, mode="apply", user_id=user.id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/batch/preview", response_model=ReclassificationBatchResponse)
def reclassify_batch_preview(
    payload: ReclassificationBatchRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ReclassificationBatchResponse:
    return run_reclassification_batch(db, items=payload.items, mode="preview", user_id=user.id)


@router.post("/batch/apply", response_model=ReclassificationBatchResponse)
def reclassify_batch_apply(
    payload: ReclassificationBatchRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ReclassificationBatchResponse:
    return run_reclassification_batch(db, items=payload.items, mode="apply", user_id=user.id)
