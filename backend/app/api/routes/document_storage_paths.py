"""CRUD API for document_storage_paths."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.document_storage_path import DocumentStoragePath
from app.models.user import User

router = APIRouter(prefix="/document-storage-paths", tags=["document-storage-paths"])


class DocumentStoragePathOut(BaseModel):
    id: str
    ort: str
    document_type: str | None
    local_path: str
    sharepoint_url: str | None

    model_config = {"from_attributes": True}


class DocumentStoragePathPatch(BaseModel):
    local_path: str | None = None
    sharepoint_url: str | None = None
    document_type: str | None = None


@router.get("", response_model=list[DocumentStoragePathOut])
def list_document_storage_paths(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[DocumentStoragePathOut]:
    rows = db.execute(select(DocumentStoragePath).order_by(DocumentStoragePath.ort.asc())).scalars().all()
    return [
        DocumentStoragePathOut(
            id=str(row.id),
            ort=row.ort,
            document_type=row.document_type,
            local_path=row.local_path,
            sharepoint_url=row.sharepoint_url,
        )
        for row in rows
    ]


@router.patch("/{path_id}", response_model=DocumentStoragePathOut)
def patch_document_storage_path(
    path_id: str,
    payload: DocumentStoragePathPatch,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> DocumentStoragePathOut:
    row = db.get(DocumentStoragePath, path_id)
    if row is None:
        raise HTTPException(status_code=404, detail="document storage path not found")
    if payload.local_path is not None:
        row.local_path = payload.local_path
    if payload.sharepoint_url is not None:
        row.sharepoint_url = payload.sharepoint_url
    if payload.document_type is not None:
        row.document_type = payload.document_type or None
    db.commit()
    db.refresh(row)
    return DocumentStoragePathOut(
        id=str(row.id),
        ort=row.ort,
        document_type=row.document_type,
        local_path=row.local_path,
        sharepoint_url=row.sharepoint_url,
    )
