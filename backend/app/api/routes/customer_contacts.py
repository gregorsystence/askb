"""Customer contacts CRUD routes."""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.models.user import User
from app.schemas.customer import (
    CustomerContactCreate,
    CustomerContactRead,
    CustomerContactUpdate,
)
from app.services.entity_crm_enrichment_jobs import schedule_customer_contact_crm_enrichment


router = APIRouter(prefix="/customer-contacts", tags=["customer-contacts"])


def _trim_or_none(value: str | None) -> str | None:
    if value is None:
        return None
    v = str(value).strip()
    return v or None


@router.get("", response_model=list[CustomerContactRead], summary="List customer contacts")
def list_customer_contacts(
    q: str | None = None,
    customer_id: UUID | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[CustomerContactRead]:
    stmt = select(CustomerContact).where(CustomerContact.deleted_at.is_(None))
    if customer_id:
        stmt = stmt.where(CustomerContact.customer_id == customer_id)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                CustomerContact.first_name.ilike(needle),
                CustomerContact.last_name.ilike(needle),
                CustomerContact.email.ilike(needle),
                CustomerContact.phone.ilike(needle),
                CustomerContact.position.ilike(needle),
            )
        )
    stmt = stmt.order_by(CustomerContact.last_name.asc(), CustomerContact.first_name.asc().nullslast())
    rows = db.execute(stmt).scalars().all()
    return [CustomerContactRead.model_validate(r) for r in rows]


@router.post("", response_model=CustomerContactRead, status_code=201, summary="Create customer contact")
def create_customer_contact(
    payload: CustomerContactCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> CustomerContactRead:
    customer = db.get(Customer, payload.customer_id)
    if not customer or customer.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Customer not found")

    row = CustomerContact(
        customer_id=payload.customer_id,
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
    background_tasks.add_task(schedule_customer_contact_crm_enrichment, row.id)
    return CustomerContactRead.model_validate(row)


@router.put("/{contact_id}", response_model=CustomerContactRead, summary="Update customer contact")
def update_customer_contact(
    contact_id: UUID,
    payload: CustomerContactUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> CustomerContactRead:
    row = db.get(CustomerContact, contact_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Customer contact not found")

    data = payload.model_dump(exclude_unset=True)
    if "customer_id" in data and data["customer_id"] is not None:
        customer = db.get(Customer, data["customer_id"])
        if not customer or customer.deleted_at is not None:
            raise HTTPException(status_code=404, detail="Customer not found")
        row.customer_id = data["customer_id"]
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
    return CustomerContactRead.model_validate(row)


@router.delete("/{contact_id}", summary="Soft-delete customer contact")
def delete_customer_contact(
    contact_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, str]:
    row = db.get(CustomerContact, contact_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Customer contact not found")
    row.deleted_at = datetime.now(tz=UTC)
    db.commit()
    return {"ok": "true", "id": str(contact_id)}
