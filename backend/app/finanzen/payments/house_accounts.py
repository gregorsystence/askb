"""ASKB house accounts (mandant) + Kai private accounts (other_contact) — seed + own_iban resolution."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.finanzen.payments.csv_profiles import normalize_iban
from app.models.banking_account import BankingAccount
from app.models.finanzen import PaymentsCsvReference
from app.models.other_contact import OtherContact
from app.services.iban_utils import parse_iban_details

ASKB_MANDANT_ID = UUID("1bf3cb31-13d2-47c2-aec5-0ffe9adc4a62")
KAI_EMAIL = "kai.bischoff72@gmail.com"
KAI_CONTACT_LABEL = "Kai Bischoff"
KAI_NOTES = (
    "Privatperson / Inhaber ASKB Anlagenservice\n"
    "Heidestraße 24a, 06901 Kemberg"
)

DKB_GIRO_IBAN = "DE22120300001072060518"
SPARKASSE_PRIVAT_IBAN = "DE75500240246381060801"
SANTANDER_PRIVAT_IBAN = "DE37100101780571790649"
DKB_DARLEHEN_IBAN = "DE75120300006704607743"

INHABER_PRIVATE_IBANS = frozenset(
    {
        normalize_iban(SPARKASSE_PRIVAT_IBAN),
        normalize_iban(SANTANDER_PRIVAT_IBAN),
        normalize_iban(DKB_DARLEHEN_IBAN),
    }
)

N26_BANKNAME = "N26 Bank (Hauptkonto)"
DKB_BANKNAME = "Deutsche Kreditbank (Geschäft)"
POSTBANK_BANKNAME = "Postbank (Geschäft)"
SPARKASSE_BANKNAME = "Sparkasse (privat)"
SANTANDER_BANKNAME = "Santander Consumer (privat)"
DKB_DARLEHEN_BANKNAME = "DKB Darlehen (privat)"

# BB posting-account number → bankname mapping for own-account resolution
# when BB transactions/get doesn't return an IBAN.
BB_ACCOUNT_TO_BANKNAME: dict[str, str] = {
    "1200": POSTBANK_BANKNAME,
}


@dataclass(frozen=True)
class OwnAccountResolution:
    own_iban: str | None
    own_bic: str | None
    own_account_holder: str | None
    source: str


@dataclass(frozen=True)
class OwnHouseBankResolution:
    own_bank_account_id: UUID | None
    mandant_id: UUID | None
    own_iban: str | None
    own_bic: str | None
    own_account_holder: str | None
    bankname: str | None
    source: str


def _iban_details(iban: str | None) -> dict[str, Any]:
    if not iban:
        return {}
    return parse_iban_details(normalize_iban(iban))


def _find_bank_by_iban(db: Session, iban: str | None) -> BankingAccount | None:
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


def _find_mandant_house_by_iban(db: Session, iban: str | None) -> BankingAccount | None:
    bank = _find_bank_by_iban(db, iban)
    if bank is None:
        return None
    if str(bank.owner_kind or "").strip().lower() != "mandant":
        return None
    return bank


def _find_mandant_house_by_bankname(
    db: Session,
    *,
    needle: str,
    mandant_id: UUID | None = None,
) -> BankingAccount | None:
    needle_lower = needle.lower()
    stmt = (
        select(BankingAccount)
        .where(
            BankingAccount.deleted_at.is_(None),
            BankingAccount.owner_kind == "mandant",
            func.lower(BankingAccount.bankname).contains(needle_lower),
        )
        .order_by(BankingAccount.updated_at.desc())
        .limit(1)
    )
    if mandant_id:
        stmt = stmt.where(BankingAccount.owner_id == mandant_id)
    else:
        stmt = stmt.where(BankingAccount.owner_id == ASKB_MANDANT_ID)
    return db.execute(stmt).scalar_one_or_none()


def _house_resolution_from_bank(bank: BankingAccount, *, source: str) -> OwnHouseBankResolution:
    mandant_id = bank.owner_id if str(bank.owner_kind or "").strip().lower() == "mandant" else None
    return OwnHouseBankResolution(
        own_bank_account_id=bank.id,
        mandant_id=mandant_id,
        own_iban=normalize_iban(bank.iban) if bank.iban else None,
        own_bic=bank.bic,
        own_account_holder=bank.account_holder_name or KAI_CONTACT_LABEL,
        bankname=bank.bankname,
        source=source,
    )


def _legacy_from_house(resolution: OwnHouseBankResolution) -> OwnAccountResolution:
    return OwnAccountResolution(
        own_iban=resolution.own_iban,
        own_bic=resolution.own_bic,
        own_account_holder=resolution.own_account_holder,
        source=resolution.source,
    )


def resolve_own_house_bank(
    db: Session,
    *,
    own_iban: str | None = None,
    queue_id: UUID | None = None,
    bb_payload: dict | None = None,
) -> OwnHouseBankResolution | None:
    """Resolve mandant house account (N26/DKB) — never other_contact private accounts."""
    payload = dict(bb_payload or {})
    norm_iban = normalize_iban(own_iban)
    if not norm_iban:
        norm_iban = normalize_iban(
            payload.get("csv_own_iban")
            or payload.get("account")
            or payload.get("own_iban")
            or payload.get("iban")
        )

    if norm_iban:
        bank = _find_mandant_house_by_iban(db, norm_iban)
        if bank:
            return _house_resolution_from_bank(bank, source="iban_match")
        if norm_iban == normalize_iban(DKB_GIRO_IBAN):
            dkb = _find_mandant_house_by_bankname(db, needle="kreditbank")
            if dkb:
                return _house_resolution_from_bank(dkb, source="profile_dkb")

    # BB own-account resolution via posting-account number (e.g. "1200" → Postbank)
    bb_acct = str(payload.get("bb_own_account") or "").strip()
    if bb_acct and bb_acct in BB_ACCOUNT_TO_BANKNAME:
        bankname_needle = BB_ACCOUNT_TO_BANKNAME[bb_acct]
        bank = _find_mandant_house_by_bankname(db, needle=bankname_needle.split("(")[0].strip())
        if bank:
            return _house_resolution_from_bank(bank, source=f"bb_account_{bb_acct}")

    from app.finanzen.payments.csv_reference_match import get_linked_csv_reference

    ref = get_linked_csv_reference(db, queue_id=queue_id, bb_payload=payload)
    profile = str(
        (ref.source_bank_profile if ref else None)
        or payload.get("csv_source_bank_profile")
        or ""
    ).strip().lower()

    if profile == "dkb" or (ref and not ref.own_iban and profile == "dkb"):
        dkb = _find_mandant_house_by_bankname(db, needle="kreditbank")
        if dkb is None:
            dkb = upsert_banking_account(
                db,
                owner_kind="mandant",
                owner_id=ASKB_MANDANT_ID,
                bankname=DKB_BANKNAME,
                iban=DKB_GIRO_IBAN,
                account_holder_name=KAI_CONTACT_LABEL,
            )
        if dkb:
            return _house_resolution_from_bank(dkb, source="profile_dkb")

    if profile == "n26":
        n26 = _find_mandant_house_by_bankname(db, needle="n26")
        if n26:
            # Label-only: N26 mandant row may exist without IBAN — bankname is enough for lists.
            return _house_resolution_from_bank(n26, source="profile_n26_db")

    if ref and ref.own_iban:
        bank = _find_mandant_house_by_iban(db, ref.own_iban)
        if bank:
            return _house_resolution_from_bank(bank, source="csv_own_iban")

    return None


def resolve_kai_other_contact_id(db: Session) -> UUID | None:
    email = KAI_EMAIL.lower()
    row = db.execute(
        select(OtherContact).where(
            OtherContact.deleted_at.is_(None),
            func.lower(OtherContact.email) == email,
        )
    ).scalar_one_or_none()
    return row.id if row else None


def is_inhaber_private_bank(db: Session, bank: BankingAccount | None) -> bool:
    """True only for Kai Bischoff seeded private IBANs on his other_contact row."""
    if bank is None or bank.deleted_at is not None:
        return False
    if str(bank.owner_kind or "").strip().lower() != "other_contact":
        return False
    iban_norm = normalize_iban(bank.iban)
    if not iban_norm or iban_norm not in INHABER_PRIVATE_IBANS:
        return False
    kai_id = resolve_kai_other_contact_id(db)
    return bool(kai_id and bank.owner_id == kai_id)


def upsert_kai_other_contact(db: Session) -> OtherContact:
    email = KAI_EMAIL.lower()
    row = db.execute(
        select(OtherContact).where(
            OtherContact.deleted_at.is_(None),
            func.lower(OtherContact.email) == email,
        )
    ).scalar_one_or_none()
    if row:
        row.contact_label = KAI_CONTACT_LABEL
        row.firma = row.firma or "Privat"
        row.entity_kind_hint = "private_person"
        row.contact_match_kind = "manual"
        row.source = row.source or "payments_seed"
        row.notes = KAI_NOTES
        row.active = True
        return row
    row = OtherContact(
        email=email,
        firma="Privat",
        contact_label=KAI_CONTACT_LABEL,
        entity_kind_hint="private_person",
        contact_match_kind="manual",
        source="payments_seed",
        notes=KAI_NOTES,
        active=True,
    )
    db.add(row)
    db.flush()
    return row


def upsert_banking_account(
    db: Session,
    *,
    owner_kind: str,
    owner_id: UUID,
    bankname: str,
    iban: str | None,
    account_holder_name: str,
) -> BankingAccount:
    existing = _find_bank_by_iban(db, iban) if iban else None
    if existing is None and iban is None:
        existing = db.execute(
            select(BankingAccount).where(
                BankingAccount.deleted_at.is_(None),
                BankingAccount.owner_kind == owner_kind,
                BankingAccount.owner_id == owner_id,
                BankingAccount.bankname == bankname,
            )
        ).scalar_one_or_none()
    details = _iban_details(iban)
    if existing:
        existing.owner_kind = owner_kind
        existing.owner_id = owner_id
        existing.bankname = bankname
        existing.account_holder_name = account_holder_name
        existing.is_active = True
        if iban:
            existing.iban = normalize_iban(iban)
        if details.get("blz"):
            existing.blz = details["blz"]
        if details.get("bic"):
            existing.bic = details["bic"]
        return existing
    row = BankingAccount(
        owner_kind=owner_kind,
        owner_id=owner_id,
        bankname=bankname,
        iban=normalize_iban(iban) if iban else None,
        blz=details.get("blz"),
        bic=details.get("bic"),
        account_holder_name=account_holder_name,
        is_active=True,
    )
    db.add(row)
    db.flush()
    return row


def seed_owner_accounts(
    db: Session,
    *,
    n26_iban: str | None = None,
    postbank_iban: str | None = None,
) -> dict[str, Any]:
    kai = upsert_kai_other_contact(db)
    kai_id = kai.id
    stats: dict[str, Any] = {"kai_other_contact_id": str(kai_id) if kai_id else None, "accounts": []}

    account_specs = [
        ("mandant", ASKB_MANDANT_ID, N26_BANKNAME, n26_iban, KAI_CONTACT_LABEL),
        ("mandant", ASKB_MANDANT_ID, DKB_BANKNAME, DKB_GIRO_IBAN, KAI_CONTACT_LABEL),
        ("mandant", ASKB_MANDANT_ID, POSTBANK_BANKNAME, postbank_iban, KAI_CONTACT_LABEL),
        ("other_contact", kai_id, SPARKASSE_BANKNAME, SPARKASSE_PRIVAT_IBAN, KAI_CONTACT_LABEL),
        ("other_contact", kai_id, SANTANDER_BANKNAME, SANTANDER_PRIVAT_IBAN, KAI_CONTACT_LABEL),
        ("other_contact", kai_id, DKB_DARLEHEN_BANKNAME, DKB_DARLEHEN_IBAN, KAI_CONTACT_LABEL),
    ]
    for owner_kind, owner_id, bankname, iban, holder in account_specs:
        if owner_kind == "other_contact" and not kai_id:
            continue
        acct = upsert_banking_account(
            db,
            owner_kind=owner_kind,
            owner_id=owner_id,
            bankname=bankname,
            iban=iban,
            account_holder_name=holder,
        )
        stats["accounts"].append(
            {
                "bankname": bankname,
                "iban": acct.iban,
                "owner_kind": owner_kind,
                "id": str(acct.id) if getattr(acct, "id", None) else None,
            }
        )
    return stats


def resolve_own_account_from_csv_ref(
    db: Session,
    ref: PaymentsCsvReference | None,
) -> OwnAccountResolution | None:
    if ref is None:
        return None
    house = resolve_own_house_bank(db, own_iban=ref.own_iban, bb_payload={"csv_source_bank_profile": ref.source_bank_profile})
    if house:
        return _legacy_from_house(house)
    profile = str(ref.source_bank_profile or "").strip().lower()
    if ref.own_iban:
        details = _iban_details(ref.own_iban)
        return OwnAccountResolution(
            own_iban=normalize_iban(ref.own_iban),
            own_bic=details.get("bic"),
            own_account_holder=ref.own_account_label or KAI_CONTACT_LABEL,
            source="csv_own_iban",
        )
    if profile == "dkb":
        details = _iban_details(DKB_GIRO_IBAN)
        return OwnAccountResolution(
            own_iban=DKB_GIRO_IBAN,
            own_bic=details.get("bic"),
            own_account_holder=ref.own_account_label or KAI_CONTACT_LABEL,
            source="profile_dkb",
        )
    if profile == "n26":
        n26 = _find_mandant_house_by_bankname(db, needle="n26")
        if n26 and n26.iban:
            return OwnAccountResolution(
                own_iban=normalize_iban(n26.iban),
                own_bic=n26.bic,
                own_account_holder=ref.own_account_label or "Hauptkonto",
                source="profile_n26_db",
            )
        return OwnAccountResolution(
            own_iban=None,
            own_bic=None,
            own_account_holder=ref.own_account_label or "Hauptkonto",
            source="profile_n26_pending",
        )
    return None


def resolve_own_account_for_item(
    db: Session,
    *,
    queue_id: UUID | None,
    bb_payload: dict | None,
) -> OwnAccountResolution | None:
    payload = dict(bb_payload or {})
    house = resolve_own_house_bank(db, queue_id=queue_id, bb_payload=payload)
    if house:
        return _legacy_from_house(house)
    from app.finanzen.payments.csv_reference_match import get_linked_csv_reference

    ref = get_linked_csv_reference(db, queue_id=queue_id, bb_payload=payload)
    resolved = resolve_own_account_from_csv_ref(db, ref)
    if resolved:
        return resolved
    csv_profile = str(payload.get("csv_source_bank_profile") or "").strip().lower()
    csv_own = normalize_iban(payload.get("csv_own_iban"))
    if csv_own:
        details = _iban_details(csv_own)
        return OwnAccountResolution(
            own_iban=csv_own,
            own_bic=details.get("bic"),
            own_account_holder=str(payload.get("csv_own_account_label") or "Hauptkonto"),
            source="bb_payload_csv_own_iban",
        )
    if csv_profile == "dkb":
        details = _iban_details(DKB_GIRO_IBAN)
        return OwnAccountResolution(
            own_iban=DKB_GIRO_IBAN,
            own_bic=details.get("bic"),
            own_account_holder=KAI_CONTACT_LABEL,
            source="bb_payload_profile_dkb",
        )
    if csv_profile == "n26":
        n26 = _find_mandant_house_by_bankname(db, needle="n26")
        if n26 and n26.iban:
            return OwnAccountResolution(
                own_iban=normalize_iban(n26.iban),
                own_bic=n26.bic,
                own_account_holder="Hauptkonto",
                source="bb_payload_profile_n26_db",
            )
    # BB own_iban injected by sync_bb.py from config
    bb_own_iban = normalize_iban(payload.get("bb_own_iban"))
    if bb_own_iban:
        bank = _find_mandant_house_by_iban(db, bb_own_iban)
        if bank:
            return _legacy_from_house(_house_resolution_from_bank(bank, source="bb_own_iban"))
        details = _iban_details(bb_own_iban)
        return OwnAccountResolution(
            own_iban=bb_own_iban,
            own_bic=details.get("bic"),
            own_account_holder=KAI_CONTACT_LABEL,
            source="bb_own_iban_config",
        )
    own_from_bb = normalize_iban(
        payload.get("account") or payload.get("own_iban") or payload.get("iban")
    )
    if own_from_bb:
        details = _iban_details(own_from_bb)
        return OwnAccountResolution(
            own_iban=own_from_bb,
            own_bic=details.get("bic"),
            own_account_holder=KAI_CONTACT_LABEL,
            source="bb_payload",
        )
    return None


def apply_own_house_bank_to_target(target, resolution: OwnHouseBankResolution) -> bool:
    """Apply house bank resolution fields to stage item or committed payment row."""
    changed = False
    if resolution.own_bank_account_id and getattr(target, "own_bank_account_id", None) != resolution.own_bank_account_id:
        target.own_bank_account_id = resolution.own_bank_account_id
        changed = True
    if resolution.mandant_id and getattr(target, "mandant_id", None) != resolution.mandant_id:
        if hasattr(target, "mandant_id"):
            target.mandant_id = resolution.mandant_id
            changed = True
    if resolution.own_iban and str(getattr(target, "own_iban", None) or "") != resolution.own_iban:
        target.own_iban = resolution.own_iban
        changed = True
    if resolution.own_bic and str(getattr(target, "own_bic", None) or "") != resolution.own_bic:
        target.own_bic = resolution.own_bic
        changed = True
    if resolution.own_account_holder and str(getattr(target, "own_account_holder", None) or "") != resolution.own_account_holder:
        target.own_account_holder = resolution.own_account_holder
        changed = True
    return changed
