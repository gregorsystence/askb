"""Canonical local filenames for contracts (customers / contractors bucket).

Naming scheme (user-confirmed): ``YYYYMMDD_contracttype_(Vertragspartner).ext``.
Mirrors order_file_storage but keyed on contract_subtype + party_bucket.
"""
from __future__ import annotations

import re
from datetime import date, datetime, UTC
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.contractor import Contractor
from app.models.customer import Customer
from app.services.contractor_sharepoint_folders import sharepoint_folder_name_for_contractor

_FILENAME_TOKEN_RE = re.compile(r"[^a-z0-9]+")


def safe_contract_token(value: str | None, fallback: str) -> str:
    raw = str(value or "").strip().lower()
    safe = _FILENAME_TOKEN_RE.sub("_", raw).strip("_")
    safe = re.sub(r"_+", "_", safe)
    return safe or fallback


def contract_bucket_for_party(party_bucket: str | None, sender_type: str | None = None) -> str:
    bucket = str(party_bucket or "").strip().lower()
    if bucket in {"customers", "contractors"}:
        return bucket
    kind = str(sender_type or "").strip().lower()
    return "contractors" if kind == "subunternehmer" else "customers"


def _coerce_contract_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    raw = str(value).strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(raw[:10], fmt).date()
        except ValueError:
            continue
    return None


def resolve_contract_customer_name(
    db: Session,
    *,
    entity_id: str | None,
    fallback: str | None = None,
) -> str:
    prematch = str(entity_id or "").strip()
    if prematch:
        try:
            row = db.get(Customer, UUID(prematch))
        except ValueError:
            row = None
        if row and row.deleted_at is None and row.company_name:
            return str(row.company_name)
    return str(fallback or "unbekannt")


def resolve_contract_contractor_name(
    db: Session,
    *,
    entity_id: str | None,
    fallback: str | None = None,
) -> str:
    prematch = str(entity_id or "").strip()
    if prematch:
        try:
            row = db.get(Contractor, UUID(prematch))
        except ValueError:
            row = None
        if row and row.deleted_at is None:
            return sharepoint_folder_name_for_contractor(row)
    return str(fallback or "unbekannt")


def build_contract_filename(
    *,
    contract_subtype: str | None,
    contract_date: Any,
    partner_name: str | None,
    attachment_name: str | None = None,
) -> str:
    date_part = (_coerce_contract_date(contract_date) or datetime.now(UTC).date()).strftime("%Y%m%d")
    subtype_part = safe_contract_token(contract_subtype, "contract")
    name_part = safe_contract_token(partner_name, "unbekannt")
    ext = ".pdf"
    if attachment_name and "." in str(attachment_name):
        suffix = str(attachment_name).rsplit(".", 1)[-1].lower()
        if suffix and len(suffix) <= 8:
            ext = f".{suffix}"
    return f"{date_part}_{subtype_part}_({name_part}){ext}"


__all__ = [
    "build_contract_filename",
    "contract_bucket_for_party",
    "resolve_contract_contractor_name",
    "resolve_contract_customer_name",
    "safe_contract_token",
]
