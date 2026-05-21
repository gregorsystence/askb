"""Contact coverage lookup for mail-stage items."""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.contractor_contact import ContractorContact
from app.models.customer_contact import CustomerContact
from app.models.supplier_contact import SupplierContact


def _normalize_email(value: str | None) -> str | None:
    raw = str(value or "").strip().lower()
    return raw or None


def build_contact_coverage(db: Session, *, sender_email: str | None, entity_kind: str | None, entity_id: str | None) -> dict:
    email = _normalize_email(sender_email)
    matches: list[dict[str, str]] = []
    if email:
        for kind, model, label_fn in (
            ("subunternehmerkontakt", ContractorContact, lambda r: r.last_name),
            ("kundenkontakt", CustomerContact, lambda r: r.last_name),
            ("lieferantenkontakt", SupplierContact, lambda r: r.last_name),
        ):
            rows = db.execute(
                select(model).where(
                    model.deleted_at.is_(None),
                    func.lower(model.email) == email,
                )
            ).scalars().all()
            for row in rows:
                matches.append({"kind": kind, "id": str(row.id), "label": str(label_fn(row) or "")})

    parent_kind = str(entity_kind or "").strip().lower()
    parent_id = str(entity_id or "").strip()
    parent_contact_count = 0
    if parent_id:
        try:
            pid = UUID(parent_id)
        except ValueError:
            pid = None
        if pid is not None:
            if parent_kind == "subunternehmer":
                parent_contact_count = db.execute(
                    select(func.count()).select_from(ContractorContact).where(
                        ContractorContact.contractor_id == pid,
                        ContractorContact.deleted_at.is_(None),
                    )
                ).scalar_one()
            elif parent_kind == "kunde":
                parent_contact_count = db.execute(
                    select(func.count()).select_from(CustomerContact).where(
                        CustomerContact.customer_id == pid,
                        CustomerContact.deleted_at.is_(None),
                    )
                ).scalar_one()
            elif parent_kind == "lieferant":
                parent_contact_count = db.execute(
                    select(func.count()).select_from(SupplierContact).where(
                        SupplierContact.supplier_id == pid,
                        SupplierContact.deleted_at.is_(None),
                    )
                ).scalar_one()

    return {
        "sender_email_known": bool(matches),
        "matches": matches,
        "parent_has_contacts": parent_contact_count > 0,
        "parent_kind": parent_kind or None,
        "parent_contact_count": int(parent_contact_count or 0),
    }


__all__ = ["build_contact_coverage"]
