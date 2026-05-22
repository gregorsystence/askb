"""Supplier CRUD routes."""
from __future__ import annotations

import re
import unicodedata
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
from app.schemas.supplier import SupplierCreate, SupplierRead, SupplierUpdate


router = APIRouter(prefix="/suppliers", tags=["suppliers"])


def _normalize_name(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip().lower())
    return text.strip("_")


def _trim_or_none(value: str | None) -> str | None:
    if value is None:
        return None
    trimmed = str(value).strip()
    return trimmed or None


def _normalize_email_domain(value: str | None) -> str | None:
    raw = _trim_or_none(value)
    if not raw:
        return None
    if raw.startswith("@"):
        raw = raw[1:]
    return raw.lower()[:255] or None


@router.get("", response_model=list[SupplierRead], summary="List suppliers")
def list_suppliers(
    q: str | None = None,
    sort: str = "name_asc",
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[SupplierRead]:
    stmt = select(Supplier).where(Supplier.deleted_at.is_(None))
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Supplier.name.ilike(needle),
                Supplier.company.ilike(needle),
            )
        )
    if sort == "name_desc":
        stmt = stmt.order_by(Supplier.name_normalized.desc())
    elif sort == "created_desc":
        stmt = stmt.order_by(Supplier.created_at.desc())
    else:
        stmt = stmt.order_by(Supplier.name_normalized.asc())
    rows = db.execute(stmt).scalars().all()
    return [SupplierRead.model_validate(r) for r in rows]


def _resolve_supplier_name(*, name: str | None, company: str | None, first_name: str | None) -> str:
    for candidate in (name, company, first_name):
        value = _trim_or_none(candidate)
        if value:
            return value[:255]
    raise HTTPException(status_code=400, detail="company_or_name_required")


@router.post("", response_model=SupplierRead, status_code=201, summary="Create supplier")
def create_supplier(
    payload: SupplierCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> SupplierRead:
    name = _resolve_supplier_name(
        name=payload.name,
        company=payload.company,
        first_name=payload.first_name,
    )
    normalized = _normalize_name(name)
    if not normalized:
        raise HTTPException(status_code=400, detail="name not normalizable")
    row = Supplier(
        name=name,
        name_normalized=normalized[:255],
        company=_trim_or_none(payload.company),
        first_name=_trim_or_none(payload.first_name),
        category=_trim_or_none(payload.category),
        email=_trim_or_none(payload.email),
        phone=_trim_or_none(payload.phone),
        mobile_phone=_trim_or_none(payload.mobile_phone),
        fax_number=_trim_or_none(payload.fax_number),
        street=_trim_or_none(payload.street),
        house_number=_trim_or_none(payload.house_number),
        postal_code=_trim_or_none(payload.postal_code),
        city=_trim_or_none(payload.city),
        country=_trim_or_none(payload.country),
        tax_id=_trim_or_none(payload.tax_id),
        kundennummer=_trim_or_none(payload.kundennummer),
        status=_trim_or_none(payload.status) or "active",
        notes=_trim_or_none(payload.notes),
        email_domain=_normalize_email_domain(payload.email_domain),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return SupplierRead.model_validate(row)


@router.put("/{supplier_id}", response_model=SupplierRead, summary="Update supplier")
def update_supplier(
    supplier_id: UUID,
    payload: SupplierUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> SupplierRead:
    row = db.get(Supplier, supplier_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Supplier not found")

    data = payload.model_dump(exclude_unset=True)
    if "name" in data:
        resolved = _resolve_supplier_name(
            name=data.get("name"),
            company=data.get("company", row.company),
            first_name=data.get("first_name", row.first_name),
        )
        row.name = resolved
        row.name_normalized = _normalize_name(resolved)[:255]
    elif "company" in data or "first_name" in data:
        resolved = _resolve_supplier_name(
            name=row.name,
            company=data.get("company", row.company),
            first_name=data.get("first_name", row.first_name),
        )
        row.name = resolved
        row.name_normalized = _normalize_name(resolved)[:255]
    if "category" in data:
        row.category = _trim_or_none(data["category"])
    if "company" in data:
        row.company = _trim_or_none(data["company"])
    if "first_name" in data:
        row.first_name = _trim_or_none(data["first_name"])
    if "email" in data:
        row.email = _trim_or_none(data["email"])
    if "phone" in data:
        row.phone = _trim_or_none(data["phone"])
    if "mobile_phone" in data:
        row.mobile_phone = _trim_or_none(data["mobile_phone"])
    if "fax_number" in data:
        row.fax_number = _trim_or_none(data["fax_number"])
    if "street" in data:
        row.street = _trim_or_none(data["street"])
    if "house_number" in data:
        row.house_number = _trim_or_none(data["house_number"])
    if "postal_code" in data:
        row.postal_code = _trim_or_none(data["postal_code"])
    if "city" in data:
        row.city = _trim_or_none(data["city"])
    if "country" in data:
        row.country = _trim_or_none(data["country"])
    if "tax_id" in data:
        row.tax_id = _trim_or_none(data["tax_id"])
    if "kundennummer" in data:
        row.kundennummer = _trim_or_none(data["kundennummer"])
    if "status" in data and data["status"] is not None:
        row.status = str(data["status"]).strip() or row.status
    if "notes" in data:
        row.notes = _trim_or_none(data["notes"])
    if "email_domain" in data:
        row.email_domain = _normalize_email_domain(data["email_domain"])

    db.commit()
    db.refresh(row)
    return SupplierRead.model_validate(row)


@router.delete("/{supplier_id}", summary="Soft-delete supplier and its contacts")
def delete_supplier(
    supplier_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, str]:
    row = db.get(Supplier, supplier_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Supplier not found")
    now = datetime.now(tz=UTC)
    row.deleted_at = now
    contacts = db.execute(
        select(SupplierContact).where(
            SupplierContact.supplier_id == supplier_id,
            SupplierContact.deleted_at.is_(None),
        )
    ).scalars().all()
    for contact in contacts:
        contact.deleted_at = now
    db.commit()
    return {"ok": "true", "id": str(supplier_id), "contacts_deleted": str(len(contacts))}
