"""Contractor contacts CRUD routes."""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.contractor import Contractor
from app.models.contractor_contact import ContractorContact
from app.models.user import User
from app.schemas.contractor_contact import (
    ContractorContactCreate,
    ContractorContactRead,
    ContractorContactUpdate,
)


router = APIRouter(prefix="/contractor-contacts", tags=["contractor-contacts"])


def _trim_or_none(value: str | None) -> str | None:
    if value is None:
        return None
    v = str(value).strip()
    return v or None


@router.get("", response_model=list[ContractorContactRead], summary="List contractor contacts")
def list_contractor_contacts(
    q: str | None = None,
    contractor_id: UUID | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[ContractorContactRead]:
    stmt = select(ContractorContact).where(ContractorContact.deleted_at.is_(None))
    if contractor_id:
        stmt = stmt.where(ContractorContact.contractor_id == contractor_id)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                ContractorContact.first_name.ilike(needle),
                ContractorContact.last_name.ilike(needle),
                ContractorContact.email.ilike(needle),
                ContractorContact.phone.ilike(needle),
                ContractorContact.position.ilike(needle),
            )
        )
    stmt = stmt.order_by(ContractorContact.last_name.asc(), ContractorContact.first_name.asc().nullslast())
    rows = db.execute(stmt).scalars().all()
    return [ContractorContactRead.model_validate(r) for r in rows]


@router.post("", response_model=ContractorContactRead, status_code=201, summary="Create contractor contact")
def create_contractor_contact(
    payload: ContractorContactCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ContractorContactRead:
    contractor = db.get(Contractor, payload.contractor_id)
    if not contractor or contractor.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Contractor not found")

    row = ContractorContact(
        contractor_id=payload.contractor_id,
        first_name=_trim_or_none(payload.first_name),
        last_name=payload.last_name.strip()[:255],
        email=_trim_or_none(payload.email),
        phone=_trim_or_none(payload.phone),
        position=_trim_or_none(payload.position),
        notes=_trim_or_none(payload.notes),
        active=bool(payload.active),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return ContractorContactRead.model_validate(row)


@router.put("/{contact_id}", response_model=ContractorContactRead, summary="Update contractor contact")
def update_contractor_contact(
    contact_id: UUID,
    payload: ContractorContactUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ContractorContactRead:
    row = db.get(ContractorContact, contact_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Contractor contact not found")

    data = payload.model_dump(exclude_unset=True)
    if "contractor_id" in data and data["contractor_id"] is not None:
        contractor = db.get(Contractor, data["contractor_id"])
        if not contractor or contractor.deleted_at is not None:
            raise HTTPException(status_code=404, detail="Contractor not found")
        row.contractor_id = data["contractor_id"]
    if "first_name" in data:
        row.first_name = _trim_or_none(data["first_name"])
    if "last_name" in data and data["last_name"] is not None:
        last_name = str(data["last_name"]).strip()
        if not last_name:
            raise HTTPException(status_code=400, detail="last_name must not be empty")
        row.last_name = last_name[:255]
    if "email" in data:
        row.email = _trim_or_none(data["email"])
    if "phone" in data:
        row.phone = _trim_or_none(data["phone"])
    if "position" in data:
        row.position = _trim_or_none(data["position"])
    if "notes" in data:
        row.notes = _trim_or_none(data["notes"])
    if "active" in data and data["active"] is not None:
        row.active = bool(data["active"])

    db.commit()
    db.refresh(row)
    return ContractorContactRead.model_validate(row)


@router.delete("/{contact_id}", summary="Soft-delete contractor contact")
def delete_contractor_contact(
    contact_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, str]:
    row = db.get(ContractorContact, contact_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Contractor contact not found")
    row.deleted_at = datetime.now(tz=UTC)
    db.commit()
    return {"ok": "true", "id": str(contact_id)}
