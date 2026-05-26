"""Finanzamt CRUD service (supplier pattern)."""
from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.finanzen import DocumentFinanzamt, Finanzamt, FinanzamtCase, FinanzamtContact
from app.models.mandant import Mandant
from app.schemas.finanzen.finanzamt import (
    FinanzamtCaseCreate,
    FinanzamtCaseRead,
    FinanzamtCaseUpdate,
    FinanzamtContactCreate,
    FinanzamtContactRead,
    FinanzamtContactUpdate,
    FinanzamtCreate,
    FinanzamtDocumentCreate,
    FinanzamtDocumentRead,
    FinanzamtRead,
    FinanzamtUpdate,
)


def _normalize_name(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip().lower())
    return text.strip("_")


def _trim_or_none(value: str | None) -> str | None:
    if value is None:
        return None
    v = str(value).strip()
    return v or None


def _resolve_name(*, name: str | None, company: str | None) -> str:
    for candidate in (name, company):
        value = _trim_or_none(candidate)
        if value:
            return value[:255]
    return "—"


def list_offices(
    db: Session,
    *,
    mandant_id: UUID | None = None,
    q: str | None = None,
    sort: str = "name_asc",
) -> list[FinanzamtRead]:
    stmt = select(Finanzamt).where(Finanzamt.deleted_at.is_(None))
    if mandant_id:
        stmt = stmt.where(Finanzamt.mandant_id == mandant_id)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(or_(Finanzamt.name.ilike(needle), Finanzamt.company.ilike(needle)))
    if sort == "name_desc":
        stmt = stmt.order_by(Finanzamt.name_normalized.desc())
    else:
        stmt = stmt.order_by(Finanzamt.name_normalized.asc())
    rows = db.execute(stmt).scalars().all()
    return [FinanzamtRead.model_validate(r) for r in rows]


def create_office(db: Session, *, payload: FinanzamtCreate) -> FinanzamtRead:
    mandant = db.get(Mandant, payload.mandant_id)
    if not mandant or mandant.deleted_at is not None:
        raise LookupError("mandant_not_found")
    name = _resolve_name(name=payload.name, company=payload.company)
    row = Finanzamt(
        mandant_id=payload.mandant_id,
        name=name,
        name_normalized=_normalize_name(name),
        company=_trim_or_none(payload.company),
        email=_trim_or_none(payload.email),
        phone=_trim_or_none(payload.phone),
        mobile_phone=_trim_or_none(payload.mobile_phone),
        fax_number=_trim_or_none(payload.fax_number),
        street=_trim_or_none(payload.street),
        house_number=_trim_or_none(payload.house_number),
        postal_code=_trim_or_none(payload.postal_code),
        city=_trim_or_none(payload.city),
        country=_trim_or_none(payload.country) or "Deutschland",
        file_reference=_trim_or_none(payload.file_reference),
        tax_id=_trim_or_none(payload.tax_id),
        status=payload.status or "active",
        notes=_trim_or_none(payload.notes),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return FinanzamtRead.model_validate(row)


def update_office(db: Session, *, office_id: UUID, payload: FinanzamtUpdate) -> FinanzamtRead:
    row = db.get(Finanzamt, office_id)
    if not row or row.deleted_at is not None:
        raise LookupError("finanzamt_not_found")
    data = payload.model_dump(exclude_unset=True)
    if "name" in data or "company" in data:
        name = _resolve_name(name=data.get("name", row.name), company=data.get("company", row.company))
        row.name = name
        row.name_normalized = _normalize_name(name)
    for key in ("company", "email", "phone", "mobile_phone", "fax_number", "street", "house_number", "postal_code", "city", "country", "file_reference", "tax_id", "notes"):
        if key in data:
            setattr(row, key, _trim_or_none(data[key]) if key != "country" else (_trim_or_none(data[key]) or "Deutschland"))
    if "status" in data and data["status"] is not None:
        row.status = data["status"]
    db.commit()
    db.refresh(row)
    return FinanzamtRead.model_validate(row)


def delete_office(db: Session, *, office_id: UUID) -> None:
    row = db.get(Finanzamt, office_id)
    if not row or row.deleted_at is not None:
        raise LookupError("finanzamt_not_found")
    row.deleted_at = datetime.now(UTC)
    db.commit()


def list_contacts(
    db: Session,
    *,
    finanzamt_id: UUID | None = None,
    mandant_id: UUID | None = None,
    q: str | None = None,
) -> list[FinanzamtContactRead]:
    stmt = select(FinanzamtContact).where(FinanzamtContact.deleted_at.is_(None))
    if finanzamt_id:
        stmt = stmt.where(FinanzamtContact.finanzamt_id == finanzamt_id)
    if mandant_id:
        stmt = stmt.join(Finanzamt, Finanzamt.id == FinanzamtContact.finanzamt_id).where(
            Finanzamt.mandant_id == mandant_id, Finanzamt.deleted_at.is_(None)
        )
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                FinanzamtContact.first_name.ilike(needle),
                FinanzamtContact.last_name.ilike(needle),
                FinanzamtContact.email.ilike(needle),
                FinanzamtContact.phone.ilike(needle),
                FinanzamtContact.position.ilike(needle),
            )
        )
    stmt = stmt.order_by(FinanzamtContact.last_name.asc(), FinanzamtContact.first_name.asc().nullslast())
    rows = db.execute(stmt).scalars().all()
    return [FinanzamtContactRead.model_validate(r) for r in rows]


def create_contact(db: Session, *, payload: FinanzamtContactCreate) -> FinanzamtContactRead:
    office = db.get(Finanzamt, payload.finanzamt_id)
    if not office or office.deleted_at is not None:
        raise LookupError("finanzamt_not_found")
    row = FinanzamtContact(
        finanzamt_id=payload.finanzamt_id,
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
    return FinanzamtContactRead.model_validate(row)


def update_contact(db: Session, *, contact_id: UUID, payload: FinanzamtContactUpdate) -> FinanzamtContactRead:
    row = db.get(FinanzamtContact, contact_id)
    if not row or row.deleted_at is not None:
        raise LookupError("contact_not_found")
    data = payload.model_dump(exclude_unset=True)
    if "finanzamt_id" in data and data["finanzamt_id"] is not None:
        office = db.get(Finanzamt, data["finanzamt_id"])
        if not office or office.deleted_at is not None:
            raise LookupError("finanzamt_not_found")
        row.finanzamt_id = data["finanzamt_id"]
    if "first_name" in data:
        row.first_name = _trim_or_none(data["first_name"])
    if "last_name" in data:
        row.last_name = _trim_or_none(data["last_name"]) or "—"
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
    return FinanzamtContactRead.model_validate(row)


def delete_contact(db: Session, *, contact_id: UUID) -> None:
    row = db.get(FinanzamtContact, contact_id)
    if not row or row.deleted_at is not None:
        raise LookupError("contact_not_found")
    row.deleted_at = datetime.now(UTC)
    db.commit()


def list_documents(db: Session, *, mandant_id: UUID | None = None) -> list[FinanzamtDocumentRead]:
    stmt = select(DocumentFinanzamt).where(DocumentFinanzamt.deleted_at.is_(None))
    if mandant_id:
        stmt = stmt.where(DocumentFinanzamt.mandant_id == mandant_id)
    rows = db.execute(stmt.order_by(DocumentFinanzamt.document_date.desc().nullslast())).scalars().all()
    return [FinanzamtDocumentRead.model_validate(r) for r in rows]


def create_document(db: Session, *, payload: FinanzamtDocumentCreate) -> FinanzamtDocumentRead:
    row = DocumentFinanzamt(**payload.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return FinanzamtDocumentRead.model_validate(row)


def list_cases(db: Session, *, mandant_id: UUID | None = None) -> list[FinanzamtCaseRead]:
    stmt = select(FinanzamtCase).where(FinanzamtCase.deleted_at.is_(None))
    if mandant_id:
        stmt = stmt.where(FinanzamtCase.mandant_id == mandant_id)
    rows = db.execute(stmt.order_by(FinanzamtCase.deadline.asc().nullslast())).scalars().all()
    return [FinanzamtCaseRead.model_validate(r) for r in rows]


def create_case(db: Session, *, payload: FinanzamtCaseCreate) -> FinanzamtCaseRead:
    row = FinanzamtCase(**payload.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return FinanzamtCaseRead.model_validate(row)


def update_case(db: Session, *, case_id: UUID, payload: FinanzamtCaseUpdate) -> FinanzamtCaseRead:
    row = db.get(FinanzamtCase, case_id)
    if not row or row.deleted_at is not None:
        raise LookupError("case_not_found")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    db.commit()
    db.refresh(row)
    return FinanzamtCaseRead.model_validate(row)
