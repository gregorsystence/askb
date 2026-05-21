"""Storage paths CRUD API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.storage_path import StoragePath
from app.models.user import User

router = APIRouter(prefix="/storage-paths", tags=["storage-paths"])


class StoragePathOut(BaseModel):
    id: str
    logical_name: str
    document_type_code: str | None
    sharepoint_url: str | None
    local_path_template: str
    bucket: str | None
    is_active: bool

    model_config = {"from_attributes": True}


class StoragePathPatch(BaseModel):
    sharepoint_url: str | None = None
    local_path_template: str | None = None
    is_active: bool | None = None


@router.get("", response_model=list[StoragePathOut])
def list_storage_paths(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[StoragePathOut]:
    rows = db.execute(select(StoragePath).order_by(StoragePath.logical_name.asc())).scalars().all()
    return [
        StoragePathOut(
            id=str(row.id),
            logical_name=row.logical_name,
            document_type_code=row.document_type_code,
            sharepoint_url=row.sharepoint_url,
            local_path_template=row.local_path_template,
            bucket=row.bucket,
            is_active=row.is_active,
        )
        for row in rows
    ]


@router.patch("/{path_id}", response_model=StoragePathOut)
def patch_storage_path(
    path_id: str,
    payload: StoragePathPatch,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> StoragePathOut:
    row = db.get(StoragePath, path_id)
    if row is None:
        raise HTTPException(status_code=404, detail="storage path not found")
    if payload.sharepoint_url is not None:
        row.sharepoint_url = payload.sharepoint_url
    if payload.local_path_template is not None:
        row.local_path_template = payload.local_path_template
    if payload.is_active is not None:
        row.is_active = payload.is_active
    db.commit()
    db.refresh(row)
    return StoragePathOut(
        id=str(row.id),
        logical_name=row.logical_name,
        document_type_code=row.document_type_code,
        sharepoint_url=row.sharepoint_url,
        local_path_template=row.local_path_template,
        bucket=row.bucket,
        is_active=row.is_active,
    )
