"""Mandant firm-data CRUD routes."""
from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.mandant import Mandant
from app.models.mandant_contact import MandantContact
from app.models.user import User
from app.schemas.mandant import MandantCreate, MandantRead, MandantUpdate


router = APIRouter(prefix="/mandants", tags=["mandants"])


def _normalize_company_name(value: str) -> str:
    s = unicodedata.normalize("NFKD", value or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-zA-Z0-9]+", "_", s.strip().lower())
    return s.strip("_")


def _trim_or_none(value: str | None) -> str | None:
    if value is None:
        return None
    v = str(value).strip()
    return v or None


def _normalize_email_domain(value: str | None) -> str | None:
    raw = _trim_or_none(value)
    if not raw:
        return None
    if raw.startswith("@"):
        raw = raw[1:]
    return raw.lower()[:255] or None


@router.get("", response_model=list[MandantRead], summary="List mandants (firm data only)")
def list_mandants(
    q: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[MandantRead]:
    stmt = select(Mandant).where(Mandant.deleted_at.is_(None))
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(Mandant.company_name.ilike(needle))
    stmt = stmt.order_by(Mandant.company_name_normalized.asc())
    rows = db.execute(stmt).scalars().all()
    return [MandantRead.model_validate(r) for r in rows]


@router.post("", response_model=MandantRead, status_code=201, summary="Create mandant")
def create_mandant(
    payload: MandantCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MandantRead:
    name = payload.company_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="company_name required")
    normalized = _normalize_company_name(name)
    if not normalized:
        raise HTTPException(status_code=400, detail="company_name not normalizable")

    row = Mandant(
        company_name=name[:255],
        company_name_normalized=normalized[:255],
        street=_trim_or_none(payload.street),
        house_number=_trim_or_none(payload.house_number),
        postal_code=_trim_or_none(payload.postal_code),
        city=_trim_or_none(payload.city),
        country=_trim_or_none(payload.country) or "Deutschland",
        status=payload.status,
        notes=_trim_or_none(payload.notes),
        email_domain=_normalize_email_domain(payload.email_domain),
        owner_first_name=_trim_or_none(payload.owner_first_name),
        owner_last_name=_trim_or_none(payload.owner_last_name),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return MandantRead.model_validate(row)


@router.get("/{mandant_id}", response_model=MandantRead, summary="Get mandant")
def get_mandant(
    mandant_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MandantRead:
    row = db.get(Mandant, mandant_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Mandant not found")
    return MandantRead.model_validate(row)


@router.put("/{mandant_id}", response_model=MandantRead, summary="Update mandant")
def update_mandant(
    mandant_id: UUID,
    payload: MandantUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MandantRead:
    row = db.get(Mandant, mandant_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Mandant not found")

    data = payload.model_dump(exclude_unset=True)
    if "company_name" in data and data["company_name"] is not None:
        name = str(data["company_name"]).strip()
        if not name:
            raise HTTPException(status_code=400, detail="company_name must not be empty")
        row.company_name = name[:255]
        row.company_name_normalized = _normalize_company_name(name)[:255]
    if "street" in data:
        row.street = _trim_or_none(data["street"])
    if "house_number" in data:
        row.house_number = _trim_or_none(data["house_number"])
    if "postal_code" in data:
        row.postal_code = _trim_or_none(data["postal_code"])
    if "city" in data:
        row.city = _trim_or_none(data["city"])
    if "country" in data:
        row.country = _trim_or_none(data["country"]) or "Deutschland"
    if "status" in data and data["status"] is not None:
        row.status = str(data["status"]).strip() or row.status
    if "notes" in data:
        row.notes = _trim_or_none(data["notes"])
    if "email_domain" in data:
        row.email_domain = _normalize_email_domain(data["email_domain"])
    if "owner_first_name" in data:
        row.owner_first_name = _trim_or_none(data["owner_first_name"])
    if "owner_last_name" in data:
        row.owner_last_name = _trim_or_none(data["owner_last_name"])

    db.commit()
    db.refresh(row)
    return MandantRead.model_validate(row)


@router.delete("/{mandant_id}", summary="Soft-delete mandant and its contacts")
def delete_mandant(
    mandant_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, str]:
    row = db.get(Mandant, mandant_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Mandant not found")
    now = datetime.now(tz=UTC)
    row.deleted_at = now
    contacts = db.execute(
        select(MandantContact).where(
            MandantContact.mandant_id == mandant_id,
            MandantContact.deleted_at.is_(None),
        )
    ).scalars().all()
    for contact in contacts:
        contact.deleted_at = now
    db.commit()
    return {"ok": "true", "id": str(mandant_id), "contacts_deleted": str(len(contacts))}
