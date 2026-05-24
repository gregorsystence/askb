"""Entity email CRUD."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.entity_email import EntityEmail
from app.models.user import User

router = APIRouter(prefix="/entity-emails", tags=["entity-emails"])


class EntityEmailBase(BaseModel):
    owner_kind: str = Field(..., max_length=32)
    owner_id: UUID
    email: EmailStr
    label: str | None = None
    is_primary: bool = False
    use_for_matching: bool = True


class EntityEmailCreate(EntityEmailBase):
    pass


class EntityEmailUpdate(BaseModel):
    email: EmailStr | None = None
    label: str | None = None
    is_primary: bool | None = None
    use_for_matching: bool | None = None


class EntityEmailRead(EntityEmailBase):
    model_config = ConfigDict(from_attributes=True)
    id: UUID


@router.get("", response_model=list[EntityEmailRead], summary="List entity emails")
def list_entity_emails(
    owner_kind: str | None = None,
    owner_id: UUID | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[EntityEmailRead]:
    stmt = select(EntityEmail).where(EntityEmail.deleted_at.is_(None))
    if owner_kind:
        stmt = stmt.where(EntityEmail.owner_kind == owner_kind.strip().lower())
    if owner_id:
        stmt = stmt.where(EntityEmail.owner_id == owner_id)
    rows = db.execute(stmt.order_by(EntityEmail.is_primary.desc(), EntityEmail.email)).scalars().all()
    return [EntityEmailRead.model_validate(r) for r in rows]


@router.post("", response_model=EntityEmailRead, status_code=201, summary="Create entity email")
def create_entity_email(
    payload: EntityEmailCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EntityEmailRead:
    row = EntityEmail(
        owner_kind=payload.owner_kind.strip().lower(),
        owner_id=payload.owner_id,
        email=str(payload.email).strip().lower(),
        label=(payload.label or "").strip() or None,
        is_primary=payload.is_primary,
        use_for_matching=payload.use_for_matching,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return EntityEmailRead.model_validate(row)


@router.put("/{email_id}", response_model=EntityEmailRead, summary="Update entity email")
def update_entity_email(
    email_id: UUID,
    payload: EntityEmailUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EntityEmailRead:
    row = db.get(EntityEmail, email_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Entity email not found")
    data = payload.model_dump(exclude_unset=True)
    if "email" in data and data["email"]:
        data["email"] = str(data["email"]).strip().lower()
    for key, val in data.items():
        setattr(row, key, val)
    db.commit()
    db.refresh(row)
    return EntityEmailRead.model_validate(row)


@router.delete("/{email_id}", status_code=204, summary="Soft-delete entity email")
def delete_entity_email(
    email_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> None:
    row = db.get(EntityEmail, email_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Entity email not found")
    from datetime import UTC, datetime

    row.deleted_at = datetime.now(UTC)
    db.commit()
