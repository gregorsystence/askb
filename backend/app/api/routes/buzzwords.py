"""Buzzword CRUD for document_value_buzzwords."""
from __future__ import annotations

from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.document_value_buzzword import DocumentValueBuzzword
from app.models.user import User
from app.services.matchers.doc_type_buzzwords import clear_buzzword_cache
from pydantic import BaseModel, ConfigDict, Field


class BuzzwordBase(BaseModel):
    field_key: str = Field(..., max_length=64)
    locale: str | None = None
    pattern: str
    priority: int = 100
    is_regex: bool = True
    is_active: bool = True


class BuzzwordCreate(BuzzwordBase):
    pass


class BuzzwordUpdate(BaseModel):
    field_key: str | None = None
    locale: str | None = None
    pattern: str | None = None
    priority: int | None = None
    is_regex: bool | None = None
    is_active: bool | None = None


class BuzzwordRead(BuzzwordBase):
    model_config = ConfigDict(from_attributes=True)
    id: UUID


router = APIRouter(prefix="/buzzwords", tags=["buzzwords"])


@router.get("", response_model=list[BuzzwordRead], summary="List buzzwords")
def list_buzzwords(
    field_key: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[BuzzwordRead]:
    stmt = select(DocumentValueBuzzword).where(DocumentValueBuzzword.deleted_at.is_(None))
    if field_key:
        stmt = stmt.where(DocumentValueBuzzword.field_key == field_key.strip())
    rows = db.execute(stmt.order_by(DocumentValueBuzzword.field_key, DocumentValueBuzzword.priority)).scalars().all()
    return [BuzzwordRead.model_validate(r) for r in rows]


@router.post("", response_model=BuzzwordRead, status_code=201, summary="Create buzzword")
def create_buzzword(
    payload: BuzzwordCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> BuzzwordRead:
    row = DocumentValueBuzzword(id=uuid4(), **payload.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    clear_buzzword_cache()
    return BuzzwordRead.model_validate(row)


@router.put("/{buzzword_id}", response_model=BuzzwordRead, summary="Update buzzword")
def update_buzzword(
    buzzword_id: UUID,
    payload: BuzzwordUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> BuzzwordRead:
    row = db.get(DocumentValueBuzzword, buzzword_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Buzzword not found")
    for key, val in payload.model_dump(exclude_unset=True).items():
        setattr(row, key, val)
    db.commit()
    db.refresh(row)
    clear_buzzword_cache()
    return BuzzwordRead.model_validate(row)


@router.delete("/{buzzword_id}", status_code=204, summary="Soft-delete buzzword")
def delete_buzzword(
    buzzword_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> None:
    row = db.get(DocumentValueBuzzword, buzzword_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Buzzword not found")
    from datetime import UTC, datetime

    row.deleted_at = datetime.now(UTC)
    db.commit()
    clear_buzzword_cache()
