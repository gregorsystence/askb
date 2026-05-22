"""Customer firm-data CRUD routes."""
from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.models.user import User
from app.schemas.customer import CustomerCreate, CustomerRead, CustomerUpdate
from app.services.entity_crm_enrichment_jobs import schedule_customer_crm_enrichment


router = APIRouter(prefix="/customers", tags=["customers"])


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


def _normalize_customer_domain(value: str | None) -> str | None:
    raw = _trim_or_none(value)
    if not raw:
        return None
    if raw.startswith("@"):
        raw = raw[1:]
    return raw.lower()[:255] or None


@router.get("", response_model=list[CustomerRead], summary="List customers (firm data only)")
def list_customers(
    q: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[CustomerRead]:
    stmt = select(Customer).where(Customer.deleted_at.is_(None))
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(Customer.company_name.ilike(needle))
    stmt = stmt.order_by(Customer.company_name_normalized.asc())
    rows = db.execute(stmt).scalars().all()
    return [CustomerRead.model_validate(r) for r in rows]


@router.post("", response_model=CustomerRead, status_code=201, summary="Create customer")
def create_customer(
    payload: CustomerCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> CustomerRead:
    name = payload.company_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="company_name required")
    normalized = _normalize_company_name(name)
    if not normalized:
        raise HTTPException(status_code=400, detail="company_name not normalizable")

    row = Customer(
        company_name=name[:255],
        company_name_normalized=normalized[:255],
        street=_trim_or_none(payload.street),
        house_number=_trim_or_none(payload.house_number),
        postal_code=_trim_or_none(payload.postal_code),
        city=_trim_or_none(payload.city),
        country=_trim_or_none(payload.country) or "Deutschland",
        customer_email=_trim_or_none(payload.customer_email),
        customer_phone=_trim_or_none(payload.customer_phone),
        customer_domain=_normalize_customer_domain(payload.customer_domain),
        status=payload.status,
        notes=_trim_or_none(payload.notes),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    background_tasks.add_task(schedule_customer_crm_enrichment, row.id)
    return CustomerRead.model_validate(row)


@router.get("/{customer_id}", response_model=CustomerRead, summary="Get customer")
def get_customer(
    customer_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> CustomerRead:
    row = db.get(Customer, customer_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return CustomerRead.model_validate(row)


@router.put("/{customer_id}", response_model=CustomerRead, summary="Update customer")
def update_customer(
    customer_id: UUID,
    payload: CustomerUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> CustomerRead:
    row = db.get(Customer, customer_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Customer not found")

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
    if "customer_email" in data:
        row.customer_email = _trim_or_none(data["customer_email"])
    if "customer_phone" in data:
        row.customer_phone = _trim_or_none(data["customer_phone"])
    if "customer_domain" in data:
        row.customer_domain = _normalize_customer_domain(data["customer_domain"])
    if "status" in data and data["status"] is not None:
        row.status = str(data["status"]).strip() or row.status
    if "notes" in data:
        row.notes = _trim_or_none(data["notes"])

    db.commit()
    db.refresh(row)
    return CustomerRead.model_validate(row)


@router.delete("/{customer_id}", summary="Soft-delete customer and its contacts")
def delete_customer(
    customer_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, str]:
    row = db.get(Customer, customer_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Customer not found")
    now = datetime.now(tz=UTC)
    row.deleted_at = now
    contacts = db.execute(
        select(CustomerContact).where(
            CustomerContact.customer_id == customer_id,
            CustomerContact.deleted_at.is_(None),
        )
    ).scalars().all()
    for contact in contacts:
        contact.deleted_at = now
    db.commit()
    return {"ok": "true", "id": str(customer_id), "contacts_deleted": str(len(contacts))}
