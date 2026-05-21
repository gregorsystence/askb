"""Canonical local filenames for purchase orders (Kunde / Subunternehmer)."""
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


def safe_order_token(value: str | None, fallback: str) -> str:
    raw = str(value or "").strip().lower()
    safe = _FILENAME_TOKEN_RE.sub("_", raw).strip("_")
    safe = re.sub(r"_+", "_", safe)
    return safe or fallback


def order_bucket_for_entity_kind(entity_kind: str | None) -> str:
    kind = str(entity_kind or "").strip().lower()
    return "subunternehmer" if kind == "subunternehmer" else "kunde"


def _coerce_order_date(value: Any) -> date | None:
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


def resolve_customer_name(db: Session, *, entity_kind: str | None, entity_id: str | None, fallback: str | None = None) -> str:
    kind = str(entity_kind or "").strip().lower()
    prematch = str(entity_id or "").strip()
    if kind == "kunde" and prematch:
        try:
            row = db.get(Customer, UUID(prematch))
        except ValueError:
            row = None
        if row and row.deleted_at is None and row.company_name:
            return str(row.company_name)
    if kind == "kundenkontakt" and prematch:
        from app.models.customer_contact import CustomerContact

        try:
            contact = db.get(CustomerContact, UUID(prematch))
        except ValueError:
            contact = None
        if contact and contact.deleted_at is None and contact.customer_id:
            customer = db.get(Customer, contact.customer_id)
            if customer and customer.deleted_at is None and customer.company_name:
                return str(customer.company_name)
    return str(fallback or "unbekannt")


def resolve_subcontractor_name(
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


def customer_folder_name_no_spaces(company_name: str | None) -> str:
    return re.sub(r"\s+", "", str(company_name or "").strip()) or "unbekannt"


def build_order_filename(
    *,
    bucket: str,
    order_date: Any,
    order_number: str | None,
    entity_name: str | None,
    attachment_name: str | None = None,
) -> str:
    date_part = (_coerce_order_date(order_date) or datetime.now(UTC).date()).strftime("%Y%m%d")
    order_nr = safe_order_token(order_number, "ohne_nr")
    name_part = safe_order_token(entity_name, "unbekannt")
    prefix = "ordersu" if bucket == "subunternehmer" else "orderkunde"
    ext = ".pdf"
    if attachment_name and "." in str(attachment_name):
        suffix = str(attachment_name).rsplit(".", 1)[-1].lower()
        if suffix and len(suffix) <= 8:
            ext = f".{suffix}"
    return f"{date_part}_{prefix}_{name_part}_{order_nr}{ext}"


__all__ = [
    "build_order_filename",
    "customer_folder_name_no_spaces",
    "order_bucket_for_entity_kind",
    "resolve_customer_name",
    "resolve_subcontractor_name",
    "safe_order_token",
]
