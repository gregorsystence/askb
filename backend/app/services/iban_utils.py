"""IBAN parsing and bank metadata hints (DE-focused)."""
from __future__ import annotations

import re
from typing import Any

# Common German BLZ → bank metadata fallback when DB has no prior row.
_DE_BLZ_HINTS: dict[str, dict[str, str]] = {
    "10011001": {"bankname": "N26 Bank", "bic": "NTSBDEB1XXX"},
    "12030000": {"bankname": "Deutsche Kreditbank", "bic": "BYLADEM1001"},
    "37040044": {"bankname": "Commerzbank", "bic": "COBADEFFXXX"},
    "12040000": {"bankname": "Commerzbank", "bic": "COBADEFFXXX"},
    "50010517": {"bankname": "ING-DiBa", "bic": "INGDDEFFXXX"},
    "70020270": {"bankname": "UniCredit Bank", "bic": "HYVEDEMMXXX"},
    "76026000": {"bankname": "Sparda-Bank Nürnberg", "bic": "GENODEF1S02"},
    "86065468": {"bankname": "Volksbank", "bic": ""},
}


def normalize_iban(value: str | None) -> str | None:
    raw = re.sub(r"\s+", "", str(value or "").strip().upper())
    return raw or None


def _iban_mod97(iban: str) -> bool:
    rearranged = iban[4:] + iban[:4]
    numeric = "".join(str(int(ch, 36)) for ch in rearranged)
    try:
        return int(numeric) % 97 == 1
    except ValueError:
        return False


def parse_iban_details(iban: str | None) -> dict[str, Any]:
    """Parse IBAN into validation + DE bank code/account parts."""
    cleaned = normalize_iban(iban)
    if not cleaned:
        return {
            "iban": None,
            "valid": False,
            "country": None,
            "blz": None,
            "account_number": None,
            "bankname": None,
            "bic": None,
            "warnings": ["IBAN fehlt"],
        }
    country = cleaned[:2]
    valid = len(cleaned) >= 15 and _iban_mod97(cleaned)
    warnings: list[str] = []
    if not valid:
        warnings.append("IBAN-Prüfziffer ungültig")

    blz: str | None = None
    account_number: str | None = None
    bankname: str | None = None
    bic: str | None = None

    if country == "DE" and len(cleaned) == 22:
        blz = cleaned[4:12]
        account_number = cleaned[12:22].lstrip("0") or cleaned[12:22]
        hint = _DE_BLZ_HINTS.get(blz)
        if hint:
            bankname = hint.get("bankname") or None
            bic = hint.get("bic") or None
    elif country != "DE":
        warnings.append(f"Land {country}: BLZ/Konto nur für DE-IBAN automatisch")

    return {
        "iban": cleaned,
        "valid": valid,
        "country": country,
        "blz": blz,
        "account_number": account_number,
        "bankname": bankname,
        "bic": bic,
        "warnings": warnings,
    }


def enrich_iban_from_db(db, parsed: dict[str, Any]) -> dict[str, Any]:
    """Fill bankname/bic from existing banking_accounts rows with same BLZ or IBAN."""
    from sqlalchemy import select

    from app.models.banking_account import BankingAccount

    out = dict(parsed)
    iban = out.get("iban")
    blz = out.get("blz")
    if iban:
        row = db.execute(
            select(BankingAccount)
            .where(BankingAccount.deleted_at.is_(None), BankingAccount.iban == iban)
            .limit(1)
        ).scalar_one_or_none()
        if row:
            out["existing_account_id"] = str(row.id)
            out["bankname"] = out.get("bankname") or row.bankname
            out["bic"] = out.get("bic") or row.bic
            out["blz"] = out.get("blz") or row.blz
            out["account_holder_name_hint"] = row.account_holder_name
            out["matched_in_db"] = True
            return out
    if blz:
        row = db.execute(
            select(BankingAccount)
            .where(BankingAccount.deleted_at.is_(None), BankingAccount.blz == blz)
            .order_by(BankingAccount.updated_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if row:
            out["bankname"] = out.get("bankname") or row.bankname
            out["bic"] = out.get("bic") or row.bic
    return out
