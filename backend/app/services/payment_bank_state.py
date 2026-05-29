"""Single source of truth for payment-stage bank account resolution."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.finanzen.payments.house_accounts import is_inhaber_private_bank
from app.models.banking_account import BankingAccount
from app.services.banking_account_service import is_banking_account_complete
from app.services.iban_utils import normalize_iban


def owner_kind_matches(entity_kind: str | None, owner_kind: str | None) -> bool:
    if not entity_kind or not owner_kind:
        return False
    kind_map = {
        "kunde": {"kunde", "customer"},
        "lieferant": {"lieferant", "supplier"},
        "subunternehmer": {"subunternehmer", "contractor"},
        "mandant": {"mandant"},
        "finanzamt": {"finanzamt"},
        "other_contact": {"other_contact"},
    }
    allowed = kind_map.get(str(entity_kind).strip().lower(), set())
    return str(owner_kind).lower() in allowed


def entity_bank_owner_kinds(entity_kind: str | None) -> tuple[str, ...]:
    kind = str(entity_kind or "").strip().lower()
    mapping = {
        "subunternehmer": ("subunternehmer", "contractor"),
        "lieferant": ("lieferant", "supplier"),
        "kunde": ("kunde", "customer"),
        "mandant": ("mandant",),
        "finanzamt": ("finanzamt",),
        "other_contact": ("other_contact",),
    }
    return mapping.get(kind, (kind,)) if kind else tuple()


def find_bank_by_iban(db: Session, iban: str | None) -> BankingAccount | None:
    norm = normalize_iban(iban)
    if not norm:
        return None
    rows = db.execute(
        select(BankingAccount).where(BankingAccount.deleted_at.is_(None), BankingAccount.iban.isnot(None))
    ).scalars().all()
    for row in rows:
        if normalize_iban(row.iban) == norm:
            return row
    return None


def _owner_matches_entity(
    bank: BankingAccount,
    *,
    entity_kind: str | None,
    entity_id: UUID | None,
) -> bool:
    if not entity_kind or not entity_id:
        return False
    return owner_kind_matches(entity_kind, bank.owner_kind) and bank.owner_id == entity_id


def _display_dict(
    db: Session,
    bank: BankingAccount,
    *,
    status: str,
    source: str,
    entity_kind: str | None,
    entity_id: UUID | None,
    link_bank_id: UUID | None = None,
) -> dict[str, Any]:
    owner_matches = _owner_matches_entity(bank, entity_kind=entity_kind, entity_id=entity_id)
    effective_id = link_bank_id if link_bank_id is not None else bank.id
    return {
        "status": status,
        "bank_account_id": str(effective_id) if effective_id else None,
        "iban": bank.iban,
        "bankname": bank.bankname,
        "bic": bank.bic,
        "account_holder_name": bank.account_holder_name,
        "owner_kind": bank.owner_kind,
        "owner_matches_entity": owner_matches,
        "is_inhaber_private": is_inhaber_private_bank(db, bank),
        "source": source,
    }


def _state_for_db_bank(
    db: Session,
    bank: BankingAccount,
    *,
    base_status: str,
    source: str,
    entity_kind: str | None,
    entity_id: UUID | None,
    allow_link_without_owner: bool = False,
) -> PaymentBankState:
    owner_matches = _owner_matches_entity(bank, entity_kind=entity_kind, entity_id=entity_id)
    complete = is_banking_account_complete(bank)

    if not complete:
        status = "incomplete"
        link_id = bank.id if (owner_matches or allow_link_without_owner) else None
    elif not owner_matches and base_status == "global_iban":
        status = "recorded_foreign"
        link_id = None
    else:
        status = base_status
        link_id = bank.id if (owner_matches or allow_link_without_owner or base_status == "linked") else None

    display = _display_dict(
        db,
        bank,
        status=status,
        source=source,
        entity_kind=entity_kind,
        entity_id=entity_id,
        link_bank_id=link_id,
    )
    return PaymentBankState(bank_account_id=link_id, display=display, status=status, source=source)


@dataclass(frozen=True)
class PaymentBankState:
    bank_account_id: UUID | None
    display: dict[str, Any] | None
    status: str
    source: str | None = None

    @property
    def is_known_in_db(self) -> bool:
        return self.status in {"linked", "recorded", "entity_recorded"}


def resolve_payment_bank_state(
    db: Session,
    *,
    bank_account_id: UUID | None = None,
    counterparty_iban: str | None = None,
    counterparty_bic: str | None = None,
    account_holder_name: str | None = None,
    entity_kind: str | None = None,
    entity_id: UUID | None = None,
    suggested_bank_account: dict | None = None,
) -> PaymentBankState:
    """One resolver for matcher, list display, preview, and commit."""
    suggested = dict(suggested_bank_account or {})
    iban_norm = normalize_iban(counterparty_iban or suggested.get("iban"))

    if bank_account_id:
        bank = db.get(BankingAccount, bank_account_id)
        if bank and bank.deleted_at is None:
            return _state_for_db_bank(
                db,
                bank,
                base_status="linked",
                source="stage_link",
                entity_kind=entity_kind,
                entity_id=entity_id,
                allow_link_without_owner=True,
            )

    existing_id = suggested.get("existing_account_id")
    if existing_id:
        try:
            bank = db.get(BankingAccount, UUID(str(existing_id)))
            if bank and bank.deleted_at is None:
                return _state_for_db_bank(
                    db,
                    bank,
                    base_status="recorded",
                    source="iban_db",
                    entity_kind=entity_kind,
                    entity_id=entity_id,
                )
        except (ValueError, TypeError):
            pass

    if iban_norm and entity_id and entity_kind:
        owner_kinds = entity_bank_owner_kinds(entity_kind)
        entity_rows = db.execute(
            select(BankingAccount).where(
                BankingAccount.deleted_at.is_(None),
                BankingAccount.owner_id == entity_id,
                BankingAccount.owner_kind.in_(owner_kinds),
            )
        ).scalars().all()
        for bank in entity_rows:
            if normalize_iban(bank.iban) == iban_norm:
                return _state_for_db_bank(
                    db,
                    bank,
                    base_status="entity_recorded",
                    source="entity_banking_account",
                    entity_kind=entity_kind,
                    entity_id=entity_id,
                    allow_link_without_owner=True,
                )

    bank = find_bank_by_iban(db, iban_norm)
    if bank:
        return _state_for_db_bank(
            db,
            bank,
            base_status="global_iban",
            source="global_iban",
            entity_kind=entity_kind,
            entity_id=entity_id,
        )

    if iban_norm or suggested:
        display = {
            "status": "missing",
            "bank_account_id": None,
            "iban": iban_norm or normalize_iban(suggested.get("iban")),
            "bankname": suggested.get("bankname"),
            "bic": suggested.get("bic") or counterparty_bic,
            "account_holder_name": suggested.get("account_holder_name") or account_holder_name,
            "owner_kind": suggested.get("owner_kind"),
            "owner_matches_entity": False,
            "is_inhaber_private": False,
            "source": "bb_csv",
        }
        return PaymentBankState(bank_account_id=None, display=display, status="missing", source="bb_csv")

    return PaymentBankState(bank_account_id=None, display=None, status="missing", source=None)


def sync_stage_item_bank_link(db: Session, item) -> UUID | None:
    """Persist resolved bank_account_id on stage item — same truth as display."""
    state = resolve_payment_bank_state(
        db,
        bank_account_id=getattr(item, "bank_account_id", None),
        counterparty_iban=getattr(item, "counterparty_iban", None),
        counterparty_bic=getattr(item, "counterparty_bic", None),
        account_holder_name=getattr(item, "account_holder_name", None),
        entity_kind=getattr(item, "entity_kind", None),
        entity_id=getattr(item, "entity_id", None),
        suggested_bank_account=getattr(item, "suggested_bank_account", None),
    )
    if state.bank_account_id:
        item.bank_account_id = state.bank_account_id
    elif getattr(item, "bank_account_id", None):
        bank = db.get(BankingAccount, item.bank_account_id)
        counterparty_iban = normalize_iban(getattr(item, "counterparty_iban", None))
        if bank and bank.deleted_at is None and normalize_iban(bank.iban) == counterparty_iban:
            owner_ok = _owner_matches_entity(
                bank,
                entity_kind=getattr(item, "entity_kind", None),
                entity_id=getattr(item, "entity_id", None),
            )
            if not owner_ok or not is_banking_account_complete(bank):
                item.bank_account_id = None
    return state.bank_account_id
