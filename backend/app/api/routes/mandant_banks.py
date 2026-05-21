"""Mandant bank account CRUD routes."""
from __future__ import annotations

import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.mandant import Mandant
from app.models.mandant_bank import MandantBank
from app.models.user import User
from app.schemas.mandant import MandantBankCreate, MandantBankRead, MandantBankUpdate


router = APIRouter(prefix="/mandant-banks", tags=["mandant-banks"])


def _trim_or_none(value: str | None) -> str | None:
    if value is None:
        return None
    v = str(value).strip()
    return v or None


def _normalize_iban(value: str | None) -> str | None:
    raw = re.sub(r"\s+", "", str(value or "").strip().upper())
    return raw or None


def _sync_mandant_firma(db: Session, row: MandantBank) -> None:
    mandant = db.get(Mandant, row.mandant_id)
    if mandant and mandant.deleted_at is None:
        row.mandant_firma = mandant.company_name


@router.get("", response_model=list[MandantBankRead], summary="List mandant bank accounts")
def list_mandant_banks(
    q: str | None = None,
    mandant_id: UUID | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[MandantBankRead]:
    stmt = select(MandantBank).where(MandantBank.deleted_at.is_(None))
    if mandant_id:
        stmt = stmt.where(MandantBank.mandant_id == mandant_id)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                MandantBank.bankname.ilike(needle),
                MandantBank.iban.ilike(needle),
                MandantBank.blz.ilike(needle),
                MandantBank.kontonummer.ilike(needle),
                MandantBank.mandant_firma.ilike(needle),
            )
        )
    stmt = stmt.order_by(MandantBank.bankname.asc())
    rows = db.execute(stmt).scalars().all()
    return [MandantBankRead.model_validate(r) for r in rows]


@router.post("", response_model=MandantBankRead, status_code=201, summary="Create mandant bank account")
def create_mandant_bank(
    payload: MandantBankCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MandantBankRead:
    mandant = db.get(Mandant, payload.mandant_id)
    if not mandant or mandant.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Mandant not found")

    row = MandantBank(
        mandant_id=payload.mandant_id,
        bankname=payload.bankname.strip()[:255],
        blz=_trim_or_none(payload.blz),
        iban=_normalize_iban(payload.iban),
        kontonummer=_trim_or_none(payload.kontonummer),
        adresse=_trim_or_none(payload.adresse),
        bank_aktiv=bool(payload.bank_aktiv),
    )
    _sync_mandant_firma(db, row)
    db.add(row)
    db.commit()
    db.refresh(row)
    return MandantBankRead.model_validate(row)


@router.put("/{bank_id}", response_model=MandantBankRead, summary="Update mandant bank account")
def update_mandant_bank(
    bank_id: UUID,
    payload: MandantBankUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MandantBankRead:
    row = db.get(MandantBank, bank_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Bank account not found")

    if payload.mandant_id is not None:
        mandant = db.get(Mandant, payload.mandant_id)
        if not mandant or mandant.deleted_at is not None:
            raise HTTPException(status_code=404, detail="Mandant not found")
        row.mandant_id = payload.mandant_id
    if payload.bankname is not None:
        row.bankname = payload.bankname.strip()[:255]
    if payload.blz is not None:
        row.blz = _trim_or_none(payload.blz)
    if payload.iban is not None:
        row.iban = _normalize_iban(payload.iban)
    if payload.kontonummer is not None:
        row.kontonummer = _trim_or_none(payload.kontonummer)
    if payload.adresse is not None:
        row.adresse = _trim_or_none(payload.adresse)
    if payload.bank_aktiv is not None:
        row.bank_aktiv = bool(payload.bank_aktiv)
    _sync_mandant_firma(db, row)
    db.commit()
    db.refresh(row)
    return MandantBankRead.model_validate(row)
