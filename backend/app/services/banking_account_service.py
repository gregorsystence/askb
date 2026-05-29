"""Unified banking_accounts create/enrich — single write path with IBAN prefill."""
from __future__ import annotations

import uuid
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.banking_account import BankingAccount
from app.services.bank_lookup import merge_bank_prefill
from app.services.iban_utils import normalize_iban


class BankingAccountIncompleteError(ValueError):
    """Raised when bankname/bic missing and allow_incomplete=False."""


def is_banking_account_complete(bank: BankingAccount | None) -> bool:
    if bank is None or bank.deleted_at is not None:
        return False
    iban = normalize_iban(bank.iban)
    if not iban:
        return False
    return bool(str(bank.bankname or "").strip() and str(bank.bic or "").strip())


def find_banking_account_by_iban(db: Session, iban: str | None) -> BankingAccount | None:
    norm = normalize_iban(iban)
    if not norm:
        return None
    rows = db.execute(
        select(BankingAccount).where(
            BankingAccount.deleted_at.is_(None),
            BankingAccount.iban.isnot(None),
        )
    ).scalars().all()
    return next((r for r in rows if normalize_iban(r.iban) == norm), None)


def _apply_fields(
    row: BankingAccount,
    *,
    owner_kind: str,
    owner_id: UUID,
    iban: str,
    bankname: str | None,
    blz: str | None,
    bic: str | None,
    account_holder_name: str | None,
    is_active: bool = True,
) -> None:
    row.owner_kind = owner_kind.strip().lower()
    row.owner_id = owner_id
    row.iban = iban
    if bankname:
        row.bankname = bankname
    if blz:
        row.blz = blz
    if bic:
        row.bic = bic
    if account_holder_name:
        row.account_holder_name = account_holder_name
    row.is_active = is_active


def create_banking_account_enriched(
    db: Session,
    *,
    owner_kind: str,
    owner_id: UUID,
    iban: str | None,
    account_holder_name: str | None = None,
    bic_hint: str | None = None,
    bankname_hint: str | None = None,
    blz_hint: str | None = None,
    allow_incomplete: bool = False,
    is_active: bool = True,
) -> BankingAccount:
    """Create or enrich a banking_accounts row using merge_bank_prefill (OpenIBAN/DB)."""
    kind = str(owner_kind or "").strip().lower()
    if not kind or not owner_id:
        raise ValueError("owner_required")
    iban_norm = normalize_iban(iban)
    if not iban_norm:
        raise ValueError("iban_required")

    holder = str(account_holder_name or "").strip() or None
    prefill: dict[str, Any] = merge_bank_prefill(
        db,
        iban_norm,
        bic_hint=bic_hint,
        bankname_hint=bankname_hint,
        account_holder_hint=holder,
    )
    bankname = str(bankname_hint or prefill.get("bankname") or "").strip() or None
    bic = str(bic_hint or prefill.get("bic") or "").strip().upper() or None
    blz = str(blz_hint or prefill.get("blz") or "").strip() or None
    holder = holder or str(prefill.get("account_holder_name_hint") or "").strip() or None

    if not holder:
        raise ValueError("account_holder_required")
    if not allow_incomplete and (not bankname or not bic):
        raise BankingAccountIncompleteError("bank_metadata_incomplete")

    existing = find_banking_account_by_iban(db, iban_norm)
    if existing:
        _apply_fields(
            existing,
            owner_kind=kind,
            owner_id=owner_id,
            iban=iban_norm,
            bankname=bankname,
            blz=blz,
            bic=bic,
            account_holder_name=holder,
            is_active=is_active,
        )
        db.add(existing)
        db.flush()
        return existing

    row = BankingAccount(
        id=uuid.uuid4(),
        owner_kind=kind,
        owner_id=owner_id,
        iban=iban_norm,
        bankname=bankname,
        blz=blz,
        bic=bic,
        account_holder_name=holder,
        is_active=is_active,
    )
    db.add(row)
    db.flush()
    return row


def enrich_existing_banking_account(
    db: Session,
    bank: BankingAccount,
    *,
    account_holder_hint: str | None = None,
) -> BankingAccount:
    """Fill missing bankname/bic/blz on an existing row via merge_bank_prefill."""
    if bank.deleted_at is not None:
        raise ValueError("bank_deleted")
    prefill = merge_bank_prefill(
        db,
        bank.iban,
        bic_hint=bank.bic,
        bankname_hint=bank.bankname,
        account_holder_hint=account_holder_hint or bank.account_holder_name,
    )
    if not bank.bankname and prefill.get("bankname"):
        bank.bankname = str(prefill["bankname"]).strip()
    if not bank.bic and prefill.get("bic"):
        bank.bic = str(prefill["bic"]).strip().upper()
    if not bank.blz and prefill.get("blz"):
        bank.blz = str(prefill["blz"]).strip()
    if not bank.account_holder_name and prefill.get("account_holder_name_hint"):
        bank.account_holder_name = str(prefill["account_holder_name_hint"]).strip()
    db.add(bank)
    db.flush()
    return bank


def list_incomplete_banking_accounts(db: Session) -> list[BankingAccount]:
    rows = db.execute(
        select(BankingAccount).where(
            BankingAccount.deleted_at.is_(None),
            BankingAccount.iban.isnot(None),
            func.coalesce(BankingAccount.bankname, "") == "",
        )
    ).scalars().all()
    out: list[BankingAccount] = []
    for row in rows:
        if not is_banking_account_complete(row):
            out.append(row)
    return out
