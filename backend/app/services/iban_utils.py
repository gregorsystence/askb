"""IBAN parsing and bank metadata hints (DE + PL)."""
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

# Polish sort codes (8 digits) — NBP/EWIB seed for common banks.
_PL_SORT_CODE_HINTS: dict[str, dict[str, str]] = {
    "10901014": {"bankname": "Santander Bank Polska", "bic": "WBKPPLPP"},
    "10901955": {"bankname": "Santander Bank Polska", "bic": "WBKPPLPP"},
    "10501012": {"bankname": "ING Bank Śląski", "bic": "INGBPLPW"},
    "11401014": {"bankname": "mBank", "bic": "BREXPLPW"},
    "10201026": {"bankname": "PKO BP", "bic": "BPKOPLPW"},
    "12401011": {"bankname": "Bank Pekao", "bic": "PKOPPLPW"},
    "11602202": {"bankname": "Bank Millennium", "bic": "BIGBPLPW"},
    "18401010": {"bankname": "Bank Pocztowy", "bic": "POCZPLP4"},
}

_PL_BANK_PREFIX_HINTS: dict[str, dict[str, str]] = {
    "1090": {"bankname": "Santander Bank Polska", "bic": "WBKPPLPP"},
    "1050": {"bankname": "ING Bank Śląski", "bic": "INGBPLPW"},
    "1140": {"bankname": "mBank", "bic": "BREXPLPW"},
    "1020": {"bankname": "PKO BP", "bic": "BPKOPLPW"},
    "1240": {"bankname": "Bank Pekao", "bic": "PKOPPLPW"},
}


def normalize_iban(value: str | None) -> str | None:
    raw = re.sub(r"[\s\-]+", "", str(value or "").strip().upper())
    return raw or None


def digits_only(value: str | None) -> str:
    return re.sub(r"\D", "", str(value or ""))


_IBAN_BODY = r"[A-Z]{2}[ \t]*[0-9]{2}(?:[ \t\-]*[A-Z0-9]){11,34}"
_IBAN_CANDIDATE = re.compile(
    rf"(?<![A-Z0-9])({_IBAN_BODY})(?![A-Z0-9])",
    re.IGNORECASE,
)
_IBAN_LABELED = re.compile(
    rf"(?:IBAN|I\.?B\.?A\.?N\.?|Konto[-\s]?IBAN)[:\s#\-]*({_IBAN_BODY})",
    re.IGNORECASE,
)
_PL_ACCOUNT_LABELED = re.compile(
    r"(?:rachunek(?:\s*bankowy)?|numer\s*rachunku|nr\.?\s*rachunku|nr\.?\s*konta|konto\s*bankowe)"
    r"[:\s#\-]*([0-9][0-9\s\-]{10,44})",
    re.I,
)
_PL_DIGIT_GROUP = re.compile(
    r"(?<![0-9])([0-9]{2}\s?[0-9]{4}\s?[0-9]{4}\s?[0-9]{4}\s?[0-9]{4}\s?[0-9]{4}\s?[0-9]{0,4})(?![0-9])",
)


def _looks_like_iban(cleaned: str) -> bool:
    return 15 <= len(cleaned) <= 34 and bool(re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]+", cleaned))


def _iban_mod97(iban: str) -> bool:
    rearranged = iban[4:] + iban[:4]
    numeric = "".join(str(int(ch, 36)) for ch in rearranged)
    try:
        return int(numeric) % 97 == 1
    except ValueError:
        return False


def _compute_iban_check_digits(country: str, bban: str) -> str:
    provisional = f"{bban}{country.upper()}00"
    numeric = "".join(str(int(ch, 36)) for ch in provisional)
    check = 98 - (int(numeric) % 97)
    return f"{check:02d}"


def nrb_digits_to_bban(digits: str) -> str | None:
    """Convert Polish NRB (26) or BBAN (24) digit string to 24-digit BBAN."""
    d = digits_only(digits)
    if len(d) == 26:
        return d[2:26]
    if len(d) == 24:
        return d
    return None


def compose_pl_iban(bban: str) -> str | None:
    if len(bban) != 24 or not bban.isdigit():
        return None
    check = _compute_iban_check_digits("PL", bban)
    return f"PL{check}{bban}"


def lookup_pl_sort_code(sort_code: str | None) -> dict[str, str | None]:
    code = digits_only(sort_code or "")
    if len(code) < 4:
        return {"bankname": None, "bic": None, "sort_code": code or None}
    exact = _PL_SORT_CODE_HINTS.get(code[:8] if len(code) >= 8 else code)
    if exact:
        return {"bankname": exact.get("bankname"), "bic": exact.get("bic"), "sort_code": code[:8]}
    prefix = _PL_BANK_PREFIX_HINTS.get(code[:4])
    if prefix:
        return {"bankname": prefix.get("bankname"), "bic": prefix.get("bic"), "sort_code": code[:8] if len(code) >= 8 else code}
    return {"bankname": None, "bic": None, "sort_code": code[:8] if len(code) >= 8 else code}


def normalize_pl_account_to_iban(raw: str | None) -> dict[str, Any]:
    """Normalize Polish NRB/BBAN (with or without PL prefix) to IBAN + bank hints."""
    cleaned = normalize_iban(raw)
    digits = digits_only(raw)
    out: dict[str, Any] = {
        "iban": None,
        "valid": False,
        "country": "PL",
        "blz": None,
        "account_number": None,
        "bankname": None,
        "bic": None,
        "source": "pl_nrb",
        "warnings": [],
    }
    if cleaned and cleaned.startswith("PL") and len(cleaned) == 28:
        out["iban"] = cleaned
        out["valid"] = _iban_mod97(cleaned)
        bban = cleaned[4:]
    else:
        bban = nrb_digits_to_bban(digits)
        if not bban:
            out["warnings"].append("Polnische Kontonummer unbekanntes Format (erwartet 24/26 Ziffern oder PL+BBAN)")
            return out
        iban = compose_pl_iban(bban)
        if not iban:
            out["warnings"].append("PL-IBAN konnte nicht berechnet werden")
            return out
        out["iban"] = iban
        out["valid"] = _iban_mod97(iban)

    sort_code = bban[:8]
    account_number = bban[8:].lstrip("0") or bban[8:]
    out["blz"] = sort_code
    out["account_number"] = account_number
    hints = lookup_pl_sort_code(sort_code)
    out["bankname"] = hints.get("bankname")
    out["bic"] = hints.get("bic")
    if not out["bankname"]:
        out["warnings"].append(f"PL Sortcode {sort_code}: Bank nicht im NBP-Seed-Katalog")
    return out


def normalize_account_to_iban(raw: str | None) -> dict[str, Any]:
    """Try IBAN as-is, then PL NRB/BBAN normalization."""
    cleaned = normalize_iban(raw)
    if cleaned and _looks_like_iban(cleaned):
        if cleaned.startswith("PL"):
            pl = normalize_pl_account_to_iban(cleaned)
            if pl.get("iban"):
                parsed = parse_iban_details(pl["iban"])
                parsed["source"] = pl.get("source") or "pl_iban"
                return parsed
        return parse_iban_details(cleaned)
    digits = digits_only(raw)
    if len(digits) in {24, 26}:
        pl = normalize_pl_account_to_iban(raw)
        if pl.get("iban"):
            parsed = parse_iban_details(pl["iban"])
            parsed["source"] = pl.get("source") or "pl_nrb"
            for w in pl.get("warnings") or []:
                warnings = list(parsed.get("warnings") or [])
                if w not in warnings:
                    warnings.append(w)
                parsed["warnings"] = warnings
            return parsed
    return parse_iban_details(cleaned)


def extract_ibans_from_text(text: str | None) -> list[str]:
    """Find IBANs in free text — compact, spaced, labeled, and PL NRB formats."""
    blob = str(text or "")
    if not blob.strip():
        return []
    seen: set[str] = set()
    ordered: list[str] = []

    def _add(raw: str) -> None:
        normalized = normalize_account_to_iban(raw)
        iban = normalized.get("iban")
        if not iban or iban in seen:
            return
        seen.add(iban)
        ordered.append(iban)

    for pattern in (_IBAN_LABELED, _IBAN_CANDIDATE):
        for match in pattern.finditer(blob):
            _add(match.group(1))

    for match in _PL_ACCOUNT_LABELED.finditer(blob):
        _add(match.group(1))

    for match in _PL_DIGIT_GROUP.finditer(blob):
        _add(match.group(1))

    valid = [iban for iban in ordered if _iban_mod97(iban)]
    invalid = [iban for iban in ordered if iban not in set(valid)]
    return valid + invalid


def first_iban_from_text(text: str | None) -> str | None:
    ibans = extract_ibans_from_text(text)
    return ibans[0] if ibans else None


def parse_iban_details(iban: str | None) -> dict[str, Any]:
    """Parse IBAN into validation + bank code/account parts (DE + PL)."""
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
    elif country == "PL" and len(cleaned) == 28:
        bban = cleaned[4:]
        blz = bban[:8]
        account_number = bban[8:].lstrip("0") or bban[8:]
        hints = lookup_pl_sort_code(blz)
        bankname = hints.get("bankname")
        bic = hints.get("bic")
        if not bankname:
            warnings.append(f"PL Sortcode {blz}: Bank nicht im NBP-Seed-Katalog")
    elif country not in {"DE", "PL"}:
        warnings.append(f"Land {country}: BLZ/Konto nur für DE/PL-IBAN automatisch")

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
        norm = normalize_iban(iban)
        rows = db.execute(
            select(BankingAccount).where(
                BankingAccount.deleted_at.is_(None),
                BankingAccount.iban.isnot(None),
            )
        ).scalars().all()
        row = next((r for r in rows if normalize_iban(r.iban) == norm), None)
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
