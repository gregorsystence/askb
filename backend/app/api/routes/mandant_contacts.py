"""Mandant contacts CRUD routes."""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.mandant import Mandant
from app.models.mandant_contact import MandantContact
from app.models.user import User
from app.schemas.mandant import (
    MandantContactCreate,
    MandantContactRead,
    MandantContactUpdate,
)


router = APIRouter(prefix="/mandant-contacts", tags=["mandant-contacts"])


def _trim_or_none(value: str | None) -> str | None:
    if value is None:
        return None
    v = str(value).strip()
    return v or None


def _normalize_email_aliases(values: list[str] | None) -> list[str] | None:
    if not values:
        return None
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in values:
        email = _trim_or_none(raw)
        if not email:
            continue
        key = email.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(email[:255])
    return cleaned or None


@router.get("", response_model=list[MandantContactRead], summary="List mandant contacts")
def list_mandant_contacts(
    q: str | None = None,
    mandant_id: UUID | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[MandantContactRead]:
    stmt = select(MandantContact).where(MandantContact.deleted_at.is_(None))
    if mandant_id:
        stmt = stmt.where(MandantContact.mandant_id == mandant_id)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                MandantContact.first_name.ilike(needle),
                MandantContact.last_name.ilike(needle),
                MandantContact.email.ilike(needle),
                MandantContact.phone.ilike(needle),
                MandantContact.position.ilike(needle),
            )
        )
    stmt = stmt.order_by(MandantContact.last_name.asc(), MandantContact.first_name.asc().nullslast())
    rows = db.execute(stmt).scalars().all()
    return [MandantContactRead.model_validate(r) for r in rows]


@router.post("", response_model=MandantContactRead, status_code=201, summary="Create mandant contact")
def create_mandant_contact(
    payload: MandantContactCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MandantContactRead:
    mandant = db.get(Mandant, payload.mandant_id)
    if not mandant or mandant.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Mandant not found")

    row = MandantContact(
        mandant_id=payload.mandant_id,
        first_name=_trim_or_none(payload.first_name),
        last_name=payload.last_name.strip()[:255],
        email=_trim_or_none(payload.email),
        email_aliases=_normalize_email_aliases(payload.email_aliases),
        phone=_trim_or_none(payload.phone),
        mobile_phone=_trim_or_none(payload.mobile_phone),
        position=_trim_or_none(payload.position),
        notes=_trim_or_none(payload.notes),
        active=bool(payload.active),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return MandantContactRead.model_validate(row)


@router.put("/{contact_id}", response_model=MandantContactRead, summary="Update mandant contact")
def update_mandant_contact(
    contact_id: UUID,
    payload: MandantContactUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MandantContactRead:
    row = db.get(MandantContact, contact_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Mandant contact not found")

    data = payload.model_dump(exclude_unset=True)
    if "mandant_id" in data and data["mandant_id"] is not None:
        mandant = db.get(Mandant, data["mandant_id"])
        if not mandant or mandant.deleted_at is not None:
            raise HTTPException(status_code=404, detail="Mandant not found")
        row.mandant_id = data["mandant_id"]
    if "first_name" in data:
        row.first_name = _trim_or_none(data["first_name"])
    if "last_name" in data and data["last_name"] is not None:
        last_name = str(data["last_name"]).strip()
        if not last_name:
            raise HTTPException(status_code=400, detail="last_name must not be empty")
        row.last_name = last_name[:255]
    if "email" in data:
        row.email = _trim_or_none(data["email"])
    if "email_aliases" in data:
        row.email_aliases = _normalize_email_aliases(data.get("email_aliases"))
    if "phone" in data:
        row.phone = _trim_or_none(data["phone"])
    if "mobile_phone" in data:
        row.mobile_phone = _trim_or_none(data["mobile_phone"])
    if "position" in data:
        row.position = _trim_or_none(data["position"])
    if "notes" in data:
        row.notes = _trim_or_none(data["notes"])
    if "active" in data and data["active"] is not None:
        row.active = bool(data["active"])

    db.commit()
    db.refresh(row)
    return MandantContactRead.model_validate(row)


@router.delete("/{contact_id}", summary="Soft-delete mandant contact")
def delete_mandant_contact(
    contact_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, str]:
    row = db.get(MandantContact, contact_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Mandant contact not found")
    row.deleted_at = datetime.now(tz=UTC)
    db.commit()
    return {"ok": "true", "id": str(contact_id)}

