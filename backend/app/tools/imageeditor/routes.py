"""Image editor tool routes (standalone)."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.contractor import Contractor
from app.models.document import Document
from app.models.user import User
from app.tools.imageeditor.pdf_page import pdf_first_page_to_jpeg_bytes
from app.tools.imageeditor.portrait import portrait_path_for_contractor

router = APIRouter(prefix="/tools/imageeditor", tags=["tools-imageeditor"])


@router.get("/contractors/{contractor_id}/portrait")
def get_contractor_portrait(
    contractor_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    contractor = db.get(Contractor, contractor_id)
    if contractor is None or contractor.deleted_at is not None:
        raise HTTPException(status_code=404, detail="contractor not found")
    path = contractor.contractor_photo_path or str(
        portrait_path_for_contractor(contractor.contractor_name, contractor.contractor_first_name)
    )
    file_path = path
    if not path or not __import__("pathlib").Path(path).is_file():
        raise HTTPException(status_code=404, detail="portrait not found")
    return FileResponse(file_path, media_type="image/jpeg")


@router.get("/contractors/{contractor_id}/schein-thumbnails")
def list_schein_thumbnails(
    contractor_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict]:
    rows = db.execute(
        select(Document).where(
            Document.owner_kind == "contractor",
            Document.owner_id == contractor_id,
            Document.deleted_at.is_(None),
        ).order_by(Document.created_at.desc()).limit(30)
    ).scalars().all()
    return [
        {
            "document_id": str(row.id),
            "file_name": row.original_filename or row.file_path,
            "mime_type": row.mime_type,
        }
        for row in rows
    ]


@router.post("/contractors/{contractor_id}/portrait")
async def upload_contractor_portrait(
    contractor_id: UUID,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    contractor = db.get(Contractor, contractor_id)
    if contractor is None or contractor.deleted_at is not None:
        raise HTTPException(status_code=404, detail="contractor not found")
    target = portrait_path_for_contractor(contractor.contractor_name, contractor.contractor_first_name)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = await file.read()
    target.write_bytes(data)
    contractor.contractor_photo_path = str(target)
    db.commit()
    return {"contractor_photo_path": contractor.contractor_photo_path}


@router.post("/contractors/{contractor_id}/portrait/from-schein/{document_id}")
def portrait_from_schein(
    contractor_id: UUID,
    document_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    contractor = db.get(Contractor, contractor_id)
    if contractor is None or contractor.deleted_at is not None:
        raise HTTPException(status_code=404, detail="contractor not found")
    doc = db.get(Document, document_id)
    if doc is None or doc.deleted_at is not None or doc.owner_id != contractor_id:
        raise HTTPException(status_code=404, detail="document not found")
    if not doc.file_path:
        raise HTTPException(status_code=404, detail="document file missing")
    pdf_bytes = __import__("pathlib").Path(doc.file_path).read_bytes()
    jpeg = pdf_first_page_to_jpeg_bytes(pdf_bytes)
    target = portrait_path_for_contractor(contractor.contractor_name, contractor.contractor_first_name)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(jpeg)
    contractor.contractor_photo_path = str(target)
    db.commit()
    return {"contractor_photo_path": contractor.contractor_photo_path, "source_document_id": str(document_id)}
