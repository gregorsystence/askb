"""Unified banking accounts CRUD."""
from __future__ import annotations

import re
import uuid
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.banking_account import BankingAccount
from app.models.user import User
from app.schemas.banking_account import BankingAccountCreate, BankingAccountRead, BankingAccountUpdate
from app.services.bank_lookup import lookup_bic_metadata, lookup_entity_bank_hints_from_invoices, merge_bank_prefill
from app.services.banking_account_service import BankingAccountIncompleteError, create_banking_account_enriched

router = APIRouter(prefix="/banking-accounts", tags=["banking-accounts"])


def _normalize_iban(value: str | None) -> str | None:
    raw = re.sub(r"\s+", "", str(value or "").strip().upper())
    return raw or None


def _owner_kind_aliases(owner_kind: str | None) -> tuple[str, ...]:
    kind = str(owner_kind or "").strip().lower()
    aliases = {
        "subunternehmer": ("subunternehmer", "contractor"),
        "contractor": ("subunternehmer", "contractor"),
        "lieferant": ("lieferant", "supplier"),
        "supplier": ("lieferant", "supplier"),
        "kunde": ("kunde", "customer"),
        "customer": ("kunde", "customer"),
        "mandant": ("mandant",),
    }
    return aliases.get(kind, (kind,)) if kind else tuple()


@router.get("", response_model=list[BankingAccountRead], summary="List banking accounts")
def list_banking_accounts(
    owner_kind: str | None = None,
    owner_id: UUID | None = None,
    q: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[BankingAccountRead]:
    stmt = select(BankingAccount).where(BankingAccount.deleted_at.is_(None))
    if owner_kind:
        kinds = _owner_kind_aliases(owner_kind)
        stmt = stmt.where(BankingAccount.owner_kind.in_(kinds))
    if owner_id:
        stmt = stmt.where(BankingAccount.owner_id == owner_id)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                BankingAccount.bankname.ilike(needle),
                BankingAccount.iban.ilike(needle),
                BankingAccount.account_holder_name.ilike(needle),
            )
        )
    rows = db.execute(stmt.order_by(BankingAccount.bankname.asc())).scalars().all()
    return [BankingAccountRead.model_validate(r) for r in rows]


@router.get("/iban-prefill", summary="Parse IBAN and suggest bank fields")
def iban_prefill(
    iban: str,
    bic: str | None = None,
    account_holder_name: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    return merge_bank_prefill(
        db,
        iban,
        bic_hint=bic,
        account_holder_hint=account_holder_name,
    )


@router.get("/bic-lookup", summary="Resolve bank name/BLZ from BIC")
def bic_lookup(
    bic: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    cleaned = (bic or "").strip().upper()
    if len(cleaned) < 8:
        raise HTTPException(status_code=422, detail="BIC ungültig")
    return lookup_bic_metadata(db, cleaned)


@router.get("/entity-bank-hints", summary="Bank hints from entity invoices and banking_accounts")
def entity_bank_hints(
    entity_kind: str,
    entity_id: UUID,
    invoice_id: UUID | None = None,
    iban: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    kind = (entity_kind or "").strip().lower()
    if kind not in {"subunternehmer", "lieferant", "kunde", "mandant"}:
        raise HTTPException(status_code=422, detail="entity_kind ungültig")
    return lookup_entity_bank_hints_from_invoices(
        db,
        entity_kind=kind,
        entity_id=entity_id,
        invoice_id=invoice_id,
        preferred_iban=iban,
    )


@router.post("", response_model=BankingAccountRead, status_code=201, summary="Create banking account")
def create_banking_account(
    payload: BankingAccountCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> BankingAccountRead:
    try:
        row = create_banking_account_enriched(
            db,
            owner_kind=payload.owner_kind,
            owner_id=payload.owner_id,
            iban=payload.iban,
            account_holder_name=payload.account_holder_name,
            bic_hint=payload.bic,
            bankname_hint=payload.bankname,
            blz_hint=payload.blz,
            allow_incomplete=True,
            is_active=payload.is_active,
        )
    except BankingAccountIncompleteError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    db.refresh(row)
    return BankingAccountRead.model_validate(row)


@router.put("/{account_id}", response_model=BankingAccountRead, summary="Update banking account")
def update_banking_account(
    account_id: UUID,
    payload: BankingAccountUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> BankingAccountRead:
    row = db.get(BankingAccount, account_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Banking account not found")
    data = payload.model_dump(exclude_unset=True)
    if "iban" in data:
        data["iban"] = _normalize_iban(data.get("iban"))
    if "bic" in data and data["bic"]:
        data["bic"] = str(data["bic"]).strip().upper()
    for key, val in data.items():
        setattr(row, key, val)
    db.commit()
    db.refresh(row)
    return BankingAccountRead.model_validate(row)


@router.delete("/{account_id}", status_code=204, summary="Soft-delete banking account")
def delete_banking_account(
    account_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> None:
    row = db.get(BankingAccount, account_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Banking account not found")
    from datetime import UTC, datetime

    row.deleted_at = datetime.now(UTC)
    db.commit()
