"""Supplier contacts CRUD routes."""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.supplier import Supplier
from app.models.supplier_contact import SupplierContact
from app.models.user import User
from app.schemas.supplier import (
    SupplierContactCreate,
    SupplierContactRead,
    SupplierContactUpdate,
)


router = APIRouter(prefix="/supplier-contacts", tags=["supplier-contacts"])


def _trim_or_none(value: str | None) -> str | None:
    if value is None:
        return None
    v = str(value).strip()
    return v or None


@router.get("", response_model=list[SupplierContactRead], summary="List supplier contacts")
def list_supplier_contacts(
    q: str | None = None,
    supplier_id: UUID | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[SupplierContactRead]:
    stmt = select(SupplierContact).where(SupplierContact.deleted_at.is_(None))
    if supplier_id:
        stmt = stmt.where(SupplierContact.supplier_id == supplier_id)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                SupplierContact.first_name.ilike(needle),
                SupplierContact.last_name.ilike(needle),
                SupplierContact.email.ilike(needle),
                SupplierContact.phone.ilike(needle),
                SupplierContact.position.ilike(needle),
            )
        )
    stmt = stmt.order_by(SupplierContact.last_name.asc(), SupplierContact.first_name.asc().nullslast())
    rows = db.execute(stmt).scalars().all()
    return [SupplierContactRead.model_validate(r) for r in rows]


@router.post("", response_model=SupplierContactRead, status_code=201, summary="Create supplier contact")
def create_supplier_contact(
    payload: SupplierContactCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> SupplierContactRead:
    supplier = db.get(Supplier, payload.supplier_id)
    if not supplier or supplier.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Supplier not found")

    row = SupplierContact(
        supplier_id=payload.supplier_id,
        first_name=_trim_or_none(payload.first_name),
        last_name=_trim_or_none(payload.last_name) or "—",
        email=_trim_or_none(payload.email),
        phone=_trim_or_none(payload.phone),
        position=_trim_or_none(payload.position),
        notes=_trim_or_none(payload.notes),
        active=bool(payload.active),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return SupplierContactRead.model_validate(row)


@router.put("/{contact_id}", response_model=SupplierContactRead, summary="Update supplier contact")
def update_supplier_contact(
    contact_id: UUID,
    payload: SupplierContactUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> SupplierContactRead:
    row = db.get(SupplierContact, contact_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Supplier contact not found")

    data = payload.model_dump(exclude_unset=True)
    if "supplier_id" in data and data["supplier_id"] is not None:
        supplier = db.get(Supplier, data["supplier_id"])
        if not supplier or supplier.deleted_at is not None:
            raise HTTPException(status_code=404, detail="Supplier not found")
        row.supplier_id = data["supplier_id"]
    if "first_name" in data:
        row.first_name = _trim_or_none(data["first_name"])
    if "last_name" in data:
        last_name = _trim_or_none(data["last_name"])
        row.last_name = last_name or "—"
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
    return SupplierContactRead.model_validate(row)


@router.delete("/{contact_id}", summary="Soft-delete supplier contact")
def delete_supplier_contact(
    contact_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, str]:
    row = db.get(SupplierContact, contact_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Supplier contact not found")
    row.deleted_at = datetime.now(tz=UTC)
    db.commit()
    return {"ok": "true", "id": str(contact_id)}
