"""Bank metadata lookup: IBAN parse, DB cache, OpenIBAN online enrichment, BIC reverse lookup."""
from __future__ import annotations

import logging
import re
from typing import Any
from uuid import UUID

import requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.banking_account import BankingAccount
from app.models.document_invoice import DocumentInvoice
from app.services.iban_utils import (
    _DE_BLZ_HINTS,
    digits_only,
    first_iban_from_text,
    normalize_account_to_iban,
    normalize_iban,
    parse_iban_details,
)

logger = logging.getLogger(__name__)

_ENTITY_SENDER_TYPES: dict[str, tuple[str, ...]] = {
    "subunternehmer": ("contractor", "subunternehmer"),
    "lieferant": ("supplier", "lieferant"),
    "kunde": ("customer", "kunde"),
    "mandant": ("mandant",),
}

_ENTITY_OWNER_KIND: dict[str, str] = {
    "subunternehmer": "subunternehmer",
    "lieferant": "lieferant",
    "kunde": "kunde",
    "mandant": "mandant",
}

_BIC_LABEL = re.compile(
    r"(?:SWIFT|BIC|Bank\s*Identifier)[:\s#]*([A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)",
    re.I,
)
_BANKNAME_LABEL = re.compile(
    r"(?:Bank(?:name)?|Name of (?:the )?bank|Nazwa banku)[:\s#]+([^\n\r]{2,80})",
    re.I,
)
_ACCOUNT_LABEL = re.compile(
    r"(?:Kontonummer|Konto[-\s]?Nr\.?|Nr\.?\s*konta|Account(?:\s*No\.?)?)[:\s#]+([0-9][0-9\s\-]{4,34})",
    re.I,
)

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
    parsed = normalize_account_to_iban(iban) if iban else parse_iban_details(iban)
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


def extract_bank_hints_from_text(text: str | None) -> dict[str, Any]:
    """Extract IBAN/BIC/bank name/account number from invoice or payment text."""
    blob = str(text or "")
    if not blob.strip():
        return {}
    out: dict[str, Any] = {}

    iban = first_iban_from_text(blob)
    if iban:
        out["iban"] = iban
        parsed = normalize_account_to_iban(iban)
        if parsed.get("blz"):
            out["blz"] = parsed["blz"]
        if parsed.get("account_number"):
            out["account_number"] = parsed["account_number"]
        if parsed.get("bankname"):
            out["bankname"] = parsed["bankname"]
        if parsed.get("bic"):
            out["bic"] = parsed["bic"]

    account_match = _ACCOUNT_LABEL.search(blob)
    if account_match and not out.get("iban"):
        acct_raw = account_match.group(1)
        pl_norm = normalize_account_to_iban(acct_raw)
        if pl_norm.get("iban"):
            out["iban"] = pl_norm["iban"]
            out["blz"] = pl_norm.get("blz")
            out["account_number"] = pl_norm.get("account_number")
            out["bankname"] = pl_norm.get("bankname")
            out["bic"] = pl_norm.get("bic")
        else:
            acct = digits_only(acct_raw)
            if acct:
                out["account_number"] = acct

    bic_match = _BIC_LABEL.search(blob)
    if bic_match:
        out["bic"] = bic_match.group(1).upper()

    bank_match = _BANKNAME_LABEL.search(blob)
    if bank_match:
        out["bankname"] = bank_match.group(1).strip().strip(":;,")

    return out


def _merge_banking_account_row(out: dict[str, Any], row: BankingAccount, *, source: str) -> None:
    _merge_field(out, "iban", normalize_iban(row.iban), source=source)
    _merge_field(out, "bic", (row.bic or "").strip().upper() or None, source=source)
    _merge_field(out, "bankname", row.bankname, source=source)
    _merge_field(out, "blz", row.blz, source=source)
    _merge_field(out, "account_holder_name_hint", row.account_holder_name, source=source)
    if row.id and not out.get("existing_account_id"):
        out["existing_account_id"] = str(row.id)


def lookup_entity_bank_hints_from_invoices(
    db: Session,
    *,
    entity_kind: str | None,
    entity_id: UUID | None,
    invoice_id: UUID | None = None,
    preferred_iban: str | None = None,
) -> dict[str, Any]:
    """Bank hints from entity banking_accounts + invoice texts (sender_reference_id)."""
    out: dict[str, Any] = {"field_sources": [], "invoice_sources": []}
    kind = str(entity_kind or "").strip().lower()
    if not kind or not entity_id:
        return out

    owner_kind = _ENTITY_OWNER_KIND.get(kind, kind)
    pref_iban = normalize_iban(preferred_iban)
    owner_kinds = (owner_kind, "contractor") if owner_kind == "subunternehmer" else (
        (owner_kind, "supplier") if owner_kind == "lieferant" else (
            (owner_kind, "customer") if owner_kind == "kunde" else (owner_kind,)
        )
    )
    bank_rows = db.execute(
        select(BankingAccount)
        .where(
            BankingAccount.deleted_at.is_(None),
            BankingAccount.owner_kind.in_(owner_kinds),
            BankingAccount.owner_id == entity_id,
        )
        .order_by(BankingAccount.is_active.desc(), BankingAccount.updated_at.desc())
        .limit(10)
    ).scalars().all()

    matched_bank: BankingAccount | None = None
    if pref_iban:
        matched_bank = next((b for b in bank_rows if normalize_iban(b.iban) == pref_iban), None)
    if matched_bank:
        _merge_banking_account_row(out, matched_bank, source="entity_banking_account")
    elif bank_rows:
        _merge_banking_account_row(out, bank_rows[0], source="entity_banking_account")

    invoice_rows: list[DocumentInvoice] = []
    if invoice_id:
        linked = db.get(DocumentInvoice, invoice_id)
        if linked and linked.deleted_at is None:
            invoice_rows.append(linked)

    sender_types = _ENTITY_SENDER_TYPES.get(kind, (kind,))
    extra = db.execute(
        select(DocumentInvoice)
        .where(
            DocumentInvoice.deleted_at.is_(None),
            DocumentInvoice.sender_reference_id == str(entity_id),
            DocumentInvoice.sender_type.in_(sender_types),
        )
        .order_by(DocumentInvoice.invoice_date.desc().nullslast(), DocumentInvoice.updated_at.desc())
        .limit(20)
    ).scalars().all()
    seen_ids = {row.id for row in invoice_rows}
    for row in extra:
        if row.id not in seen_ids:
            invoice_rows.append(row)
            seen_ids.add(row.id)

    for inv in invoice_rows:
        text = inv.invoice_text_german or inv.invoices_text_original or ""
        hints = extract_bank_hints_from_text(text)
        if not hints:
            continue
        label = inv.invoice_nr or str(inv.id)
        out["invoice_sources"].append(label)
        for key in ("iban", "bic", "bankname", "blz", "account_number"):
            if hints.get(key) and not out.get(key):
                _merge_field(out, key, hints[key], source="invoice_text")
        if pref_iban and hints.get("iban") and normalize_iban(hints.get("iban")) != pref_iban:
            continue
        if out.get("iban") and out.get("bic") and out.get("bankname"):
            break

    if out.get("iban") and (not out.get("bankname") or not out.get("bic")):
        parsed = parse_iban_details(out["iban"])
        for key in ("blz", "bankname", "bic", "account_number"):
            if parsed.get(key) and not out.get(key):
                _merge_field(out, key, parsed.get(key), source="iban_parse")
        online = lookup_iban_online(out["iban"])
        for key in ("blz", "bankname", "bic"):
            if online.get(key) and not out.get(key):
                _merge_field(out, key, online.get(key), source=online.get("source") or "openiban")

    if out.get("bic") and not out.get("bankname"):
        bic_meta = lookup_bic_metadata(db, out["bic"])
        _merge_field(out, "bankname", bic_meta.get("bankname"), source=bic_meta.get("source") or "bic_hint")
        _merge_field(out, "blz", bic_meta.get("blz"), source=bic_meta.get("source") or "bic_hint")

    out["prefill_complete"] = bool(out.get("iban") and out.get("bankname") and out.get("bic"))
    return out
