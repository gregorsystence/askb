"""Bank metadata lookup: IBAN parse, DB cache, OpenIBAN online enrichment, BIC reverse lookup."""
from __future__ import annotations

import logging
from typing import Any

import requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.banking_account import BankingAccount
from app.services.iban_utils import _DE_BLZ_HINTS, normalize_iban, parse_iban_details

logger = logging.getLogger(__name__)

_BIC_FROM_BLZ: dict[str, str] = {
    blz: str(hint.get("bic") or "").strip().upper()
    for blz, hint in _DE_BLZ_HINTS.items()
    if hint.get("bic")
}
_BANKNAME_FROM_BIC: dict[str, str] = {
    str(hint.get("bic") or "").strip().upper(): str(hint.get("bankname") or "").strip()
    for hint in _DE_BLZ_HINTS.values()
    if hint.get("bic") and hint.get("bankname")
}


def lookup_iban_online(iban: str | None) -> dict[str, Any]:
    """Fetch bank name/BIC/BLZ from OpenIBAN (DE-focused, no API key)."""
    cleaned = normalize_iban(iban)
    if not cleaned:
        return {}
    try:
        resp = requests.get(
            f"https://openiban.com/validate/{cleaned}",
            params={"getBIC": "true", "validateBankCode": "true"},
            timeout=8,
            headers={"User-Agent": "ASKB-BankLookup/1.0"},
        )
        if resp.status_code >= 400:
            return {}
        payload = resp.json()
    except Exception as exc:
        logger.info("openiban_lookup_failed iban=%s err=%s", cleaned[:8], exc)
        return {}

    bank_data = dict(payload.get("bankData") or {})
    if not bank_data:
        return {}

    return {
        "iban": payload.get("iban") or cleaned,
        "valid": bool(payload.get("valid")),
        "blz": str(bank_data.get("bankCode") or "").strip() or None,
        "bankname": str(bank_data.get("name") or "").strip() or None,
        "bic": str(bank_data.get("bic") or "").strip().upper() or None,
        "bank_city": str(bank_data.get("city") or "").strip() or None,
        "source": "openiban",
        "warnings": [str(m) for m in (payload.get("messages") or []) if m],
    }


def lookup_bic_in_db(db: Session, bic: str | None) -> dict[str, Any]:
    cleaned = str(bic or "").strip().upper()
    if len(cleaned) < 8:
        return {}
    row = db.execute(
        select(BankingAccount)
        .where(
            BankingAccount.deleted_at.is_(None),
            BankingAccount.bic == cleaned,
        )
        .order_by(BankingAccount.updated_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if not row:
        return {}
    return {
        "bic": cleaned,
        "bankname": row.bankname,
        "blz": row.blz,
        "source": "banking_accounts_db",
    }


def lookup_bic_metadata(db: Session, bic: str | None) -> dict[str, Any]:
    """Resolve bank name/BLZ from BIC via DB cache and static BLZ hints."""
    cleaned = str(bic or "").strip().upper()
    if len(cleaned) < 8:
        return {"bic": cleaned or None, "warnings": ["BIC fehlt oder zu kurz"]}

    from_db = lookup_bic_in_db(db, cleaned)
    if from_db.get("bankname"):
        return from_db

    bankname = _BANKNAME_FROM_BIC.get(cleaned)
    blz = next((code for code, code_bic in _BIC_FROM_BLZ.items() if code_bic == cleaned), None)
    if bankname or blz:
        return {
            "bic": cleaned,
            "bankname": bankname,
            "blz": blz,
            "source": "blz_hint",
        }

    return {
        "bic": cleaned,
        "bankname": None,
        "blz": None,
        "source": "unknown",
        "warnings": ["BIC nicht in DB/BLZ-Katalog — Bankname manuell prüfen"],
    }


def _merge_field(out: dict[str, Any], key: str, value: Any, *, source: str) -> None:
    if value in (None, ""):
        return
    if not out.get(key):
        out[key] = value
        sources = list(out.get("field_sources") or [])
        sources.append(f"{key}:{source}")
        out["field_sources"] = sources


def merge_bank_prefill(
    db: Session,
    iban: str | None,
    *,
    bic_hint: str | None = None,
    bankname_hint: str | None = None,
    account_holder_hint: str | None = None,
) -> dict[str, Any]:
    """Aggregate bank fields from parse, DB, OpenIBAN, and optional hints."""
    parsed = parse_iban_details(iban)
    out: dict[str, Any] = dict(parsed)
    out["field_sources"] = []

    for key in ("iban", "valid", "country", "blz", "account_number", "bankname", "bic"):
        if parsed.get(key) not in (None, ""):
            _merge_field(out, key, parsed.get(key), source="iban_parse")

    from app.services.iban_utils import enrich_iban_from_db

    enriched = enrich_iban_from_db(db, out)
    for key in ("blz", "bankname", "bic", "account_holder_name_hint", "existing_account_id", "matched_in_db"):
        if enriched.get(key) not in (None, "", False):
            out[key] = enriched.get(key)
            if key != "matched_in_db":
                _merge_field(out, key, enriched.get(key), source="banking_accounts_db")

    if out.get("iban") and (not out.get("bankname") or not out.get("bic")):
        online = lookup_iban_online(out.get("iban"))
        for key in ("blz", "bankname", "bic", "valid"):
            if online.get(key) not in (None, ""):
                _merge_field(out, key, online.get(key), source=online.get("source") or "openiban")
        for warning in online.get("warnings") or []:
            warnings = list(out.get("warnings") or [])
            if warning not in warnings:
                warnings.append(warning)
            out["warnings"] = warnings

    if bic_hint and (not out.get("bankname") or not out.get("blz")):
        bic_meta = lookup_bic_metadata(db, bic_hint)
        _merge_field(out, "bic", bic_meta.get("bic") or bic_hint, source=bic_meta.get("source") or "bic_hint")
        _merge_field(out, "bankname", bic_meta.get("bankname"), source=bic_meta.get("source") or "bic_hint")
        _merge_field(out, "blz", bic_meta.get("blz"), source=bic_meta.get("source") or "bic_hint")

    if bankname_hint and not out.get("bankname"):
        _merge_field(out, "bankname", str(bankname_hint).strip(), source="hint")

    if account_holder_hint and not out.get("account_holder_name_hint"):
        out["account_holder_name_hint"] = str(account_holder_hint).strip()

    out["prefill_complete"] = bool(
        out.get("iban")
        and out.get("bankname")
        and out.get("bic")
        and (out.get("account_holder_name_hint") or account_holder_hint)
    )
    return out
