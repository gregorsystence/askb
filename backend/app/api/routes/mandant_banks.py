"""Mandant bank account CRUD routes — proxy to banking_accounts (B1-03)."""
from __future__ import annotations

import re
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.banking_account import BankingAccount
from app.models.mandant import Mandant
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


def _to_read(db: Session, row: BankingAccount) -> MandantBankRead:
    mandant = db.get(Mandant, row.owner_id) if row.owner_kind == "mandant" else None
    return MandantBankRead(
        id=row.id,
        mandant_id=row.owner_id,
        bankname=row.bankname or "",
        blz=row.blz,
        iban=row.iban,
        kontonummer=None,
        adresse=None,
        bank_aktiv=bool(row.is_active),
        mandant_firma=mandant.company_name if mandant else row.account_holder_name,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _banking_stmt(*, mandant_id: UUID | None = None, q: str | None = None):
    stmt = select(BankingAccount).where(
        BankingAccount.deleted_at.is_(None),
        BankingAccount.owner_kind == "mandant",
    )
    if mandant_id:
        stmt = stmt.where(BankingAccount.owner_id == mandant_id)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                BankingAccount.bankname.ilike(needle),
                BankingAccount.iban.ilike(needle),
                BankingAccount.blz.ilike(needle),
                BankingAccount.account_holder_name.ilike(needle),
            )
        )
    return stmt.order_by(BankingAccount.bankname.asc())


@router.get("", response_model=list[MandantBankRead], summary="List mandant bank accounts")
def list_mandant_banks(
    q: str | None = None,
    mandant_id: UUID | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[MandantBankRead]:
    rows = db.execute(_banking_stmt(mandant_id=mandant_id, q=q)).scalars().all()
    return [_to_read(db, row) for row in rows]


@router.post("", response_model=MandantBankRead, status_code=201, summary="Create mandant bank account")
def create_mandant_bank(
    payload: MandantBankCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MandantBankRead:
    mandant = db.get(Mandant, payload.mandant_id)
    if not mandant or mandant.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Mandant not found")

    row = BankingAccount(
        owner_kind="mandant",
        owner_id=payload.mandant_id,
        bankname=payload.bankname.strip()[:255],
        blz=_trim_or_none(payload.blz),
        iban=_normalize_iban(payload.iban),
        account_holder_name=mandant.company_name,
        is_active=bool(payload.bank_aktiv),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _to_read(db, row)


@router.put("/{bank_id}", response_model=MandantBankRead, summary="Update mandant bank account")
def update_mandant_bank(
    bank_id: UUID,
    payload: MandantBankUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MandantBankRead:
    row = db.get(BankingAccount, bank_id)
    if not row or row.deleted_at is not None or row.owner_kind != "mandant":
        raise HTTPException(status_code=404, detail="Bank account not found")

    if payload.mandant_id is not None:
        mandant = db.get(Mandant, payload.mandant_id)
        if not mandant or mandant.deleted_at is not None:
            raise HTTPException(status_code=404, detail="Mandant not found")
        row.owner_id = payload.mandant_id
        row.account_holder_name = mandant.company_name
    if payload.bankname is not None:
        row.bankname = payload.bankname.strip()[:255]
    if payload.blz is not None:
        row.blz = _trim_or_none(payload.blz)
    if payload.iban is not None:
        row.iban = _normalize_iban(payload.iban)
    if payload.bank_aktiv is not None:
        row.is_active = bool(payload.bank_aktiv)
    db.commit()
    db.refresh(row)
    return _to_read(db, row)


@router.delete("/{bank_id}", status_code=204, summary="Soft-delete mandant bank account")
def delete_mandant_bank(
    bank_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> None:
    row = db.get(BankingAccount, bank_id)
    if row is None or row.deleted_at is not None or row.owner_kind != "mandant":
        raise HTTPException(status_code=404, detail="Bank account not found")
    row.deleted_at = datetime.now(UTC)
    db.commit()
