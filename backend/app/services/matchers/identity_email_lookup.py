"""Prio-1 exact-email SQL lookup for mail identity matching.

Direct ``WHERE lower(email) = probe`` across contact + entity tables.
Heuristic/token matching in ``email_bool`` is edge-case fallback only.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.contractor import Contractor
from app.models.contractor_contact import ContractorContact
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.models.entity_email import EntityEmail
from app.models.mandant import Mandant
from app.models.mandant_contact import MandantContact
from app.models.other_contact import OtherContact
from app.models.supplier import Supplier
from app.models.supplier_contact import SupplierContact

_OWNER_KIND_TO_ENTITY_KIND = {
    "mandant": "mandant",
    "kunde": "kunde",
    "customer": "kunde",
    "lieferant": "lieferant",
    "supplier": "lieferant",
    "subunternehmer": "subunternehmer",
    "contractor": "subunternehmer",
}


def _norm_email(email: str | None) -> str:
    return str(email or "").strip().lower()


def _contact_label(first_name: str | None, last_name: str | None, parent_label: str | None = None) -> str:
    label = f"{last_name or ''}, {first_name or ''}".strip(", ")
    if parent_label:
        label = f"{label} ({parent_label})".strip()
    return label or ""


def _candidate(
    *,
    kind: str,
    entity_id: str,
    label: str,
    reason: str,
    parent_entity_id: str | None = None,
    parent_entity_kind: str | None = None,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "entity_id": entity_id,
        "label": label,
        "score": 1.0,
        "source": "exact_email",
        "reason": reason,
        "parent_entity_id": parent_entity_id,
        "parent_entity_kind": parent_entity_kind,
    }


def lookup_identity_candidates_by_email(db: Session, email: str) -> list[dict[str, Any]]:
    """Return identity candidates for one normalized email via direct SQL lookups."""
    probe = _norm_email(email)
    if not probe:
        return []

    hits: list[dict[str, Any]] = []

    for mc in db.scalars(
        select(MandantContact).where(func.lower(MandantContact.email) == probe)
    ).all():
        parent = db.get(Mandant, mc.mandant_id)
        if not parent:
            continue
        hits.append(
            _candidate(
                kind="mandantkontakt",
                entity_id=str(mc.id),
                label=_contact_label(mc.first_name, mc.last_name, parent.company_name),
                reason="identity_email_lookup_mandantkontakt",
                parent_entity_id=str(parent.id),
                parent_entity_kind="mandant",
            )
        )
        hits.append(
            _candidate(
                kind="mandant",
                entity_id=str(parent.id),
                label=str(parent.company_name or parent.id),
                reason="identity_email_lookup_mandantkontakt_parent",
            )
        )

    for cc in db.scalars(
        select(CustomerContact).where(func.lower(CustomerContact.email) == probe)
    ).all():
        parent = db.get(Customer, cc.customer_id)
        if not parent:
            continue
        hits.append(
            _candidate(
                kind="kundenkontakt",
                entity_id=str(cc.id),
                label=_contact_label(cc.first_name, cc.last_name, parent.company_name),
                reason="identity_email_lookup_kundenkontakt",
                parent_entity_id=str(parent.id),
                parent_entity_kind="kunde",
            )
        )
        hits.append(
            _candidate(
                kind="kunde",
                entity_id=str(parent.id),
                label=str(parent.company_name or parent.id),
                reason="identity_email_lookup_kundenkontakt_parent",
            )
        )

    for cc in db.scalars(
        select(ContractorContact).where(func.lower(ContractorContact.email) == probe)
    ).all():
        parent = db.get(Contractor, cc.contractor_id)
        if not parent:
            continue
        parent_label = f"{parent.contractor_name} {parent.contractor_first_name or ''}".strip()
        hits.append(
            _candidate(
                kind="subunternehmerkontakt",
                entity_id=str(cc.id),
                label=_contact_label(cc.first_name, cc.last_name, parent_label),
                reason="identity_email_lookup_subunternehmerkontakt",
                parent_entity_id=str(parent.id),
                parent_entity_kind="subunternehmer",
            )
        )
        hits.append(
            _candidate(
                kind="subunternehmer",
                entity_id=str(parent.id),
                label=parent_label,
                reason="identity_email_lookup_subunternehmerkontakt_parent",
            )
        )

    for sc in db.scalars(
        select(SupplierContact).where(func.lower(SupplierContact.email) == probe)
    ).all():
        parent = db.get(Supplier, sc.supplier_id)
        if not parent:
            continue
        hits.append(
            _candidate(
                kind="lieferantenkontakt",
                entity_id=str(sc.id),
                label=_contact_label(sc.first_name, sc.last_name, parent.name),
                reason="identity_email_lookup_lieferantenkontakt",
                parent_entity_id=str(parent.id),
                parent_entity_kind="lieferant",
            )
        )
        hits.append(
            _candidate(
                kind="lieferant",
                entity_id=str(parent.id),
                label=str(parent.name or parent.id),
                reason="identity_email_lookup_lieferantenkontakt_parent",
            )
        )

    for row in db.scalars(
        select(Contractor).where(
            or_(
                func.lower(Contractor.contractor_email) == probe,
                func.lower(Contractor.contractor_email_alt_1) == probe,
                func.lower(Contractor.contractor_email_alt_2) == probe,
            )
        )
    ).all():
        hits.append(
            _candidate(
                kind="subunternehmer",
                entity_id=str(row.id),
                label=f"{row.contractor_name} {row.contractor_first_name or ''}".strip(),
                reason="identity_email_lookup_subunternehmer",
            )
        )

    for row in db.scalars(
        select(Supplier).where(func.lower(Supplier.email) == probe)
    ).all():
        hits.append(
            _candidate(
                kind="lieferant",
                entity_id=str(row.id),
                label=str(row.name or row.id),
                reason="identity_email_lookup_lieferant",
            )
        )

    for row in db.scalars(
        select(Customer).where(func.lower(Customer.customer_email) == probe)
    ).all():
        hits.append(
            _candidate(
                kind="kunde",
                entity_id=str(row.id),
                label=str(row.company_name or row.id),
                reason="identity_email_lookup_kunde",
            )
        )

    for row in db.scalars(
        select(EntityEmail).where(
            func.lower(EntityEmail.email) == probe,
            EntityEmail.use_for_matching.is_(True),
        )
    ).all():
        owner_kind = _OWNER_KIND_TO_ENTITY_KIND.get(str(row.owner_kind or "").strip().lower())
        if not owner_kind:
            continue
        entity_id = str(row.owner_id)
        label = entity_id
        if owner_kind == "mandant":
            parent = db.get(Mandant, row.owner_id)
            label = str(parent.company_name if parent else entity_id)
        elif owner_kind == "kunde":
            parent = db.get(Customer, row.owner_id)
            label = str(parent.company_name if parent else entity_id)
        elif owner_kind == "lieferant":
            parent = db.get(Supplier, row.owner_id)
            label = str(parent.name if parent else entity_id)
        elif owner_kind == "subunternehmer":
            parent = db.get(Contractor, row.owner_id)
            if parent:
                label = f"{parent.contractor_name} {parent.contractor_first_name or ''}".strip()
        hits.append(
            _candidate(
                kind=owner_kind,
                entity_id=entity_id,
                label=label,
                reason=f"identity_email_lookup_entity_emails_{owner_kind}",
            )
        )

    for row in db.scalars(
        select(OtherContact).where(
            OtherContact.deleted_at.is_(None),
            OtherContact.active.is_(True),
            func.lower(OtherContact.email) == probe,
        )
    ).all():
        hits.append(
            _candidate(
                kind="other_contact",
                entity_id=str(row.id),
                label=str(row.contact_label or row.firma or row.email or row.id),
                reason="identity_email_lookup_other_contact",
            )
        )

    # Mandant contacts may store aliases outside the primary email column.
    if not any(str(h.get("kind") or "") == "mandantkontakt" for h in hits):
        for mc in db.scalars(select(MandantContact).where(MandantContact.email_aliases.isnot(None))).all():
            aliases = [str(a or "").strip().lower() for a in (mc.email_aliases or []) if str(a or "").strip()]
            if probe not in aliases:
                continue
            parent = db.get(Mandant, mc.mandant_id)
            if not parent:
                continue
            hits.append(
                _candidate(
                    kind="mandantkontakt",
                    entity_id=str(mc.id),
                    label=_contact_label(mc.first_name, mc.last_name, parent.company_name),
                    reason="identity_email_lookup_mandantkontakt_alias",
                    parent_entity_id=str(parent.id),
                    parent_entity_kind="mandant",
                )
            )

    return hits


def lookup_identity_candidates_by_emails(db: Session, emails: list[str]) -> list[dict[str, Any]]:
    """Probe counterparty emails; return deduped exact-email candidates (score 1.0)."""
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    seen_probes: set[str] = set()
    for raw in emails:
        probe = _norm_email(raw)
        if not probe or probe in seen_probes:
            continue
        seen_probes.add(probe)
        for cand in lookup_identity_candidates_by_email(db, probe):
            key = (str(cand.get("kind") or ""), str(cand.get("entity_id") or ""))
            if key not in merged:
                merged[key] = cand
    out = list(merged.values())
    out.sort(
        key=lambda row: (
            0 if str(row.get("kind") or "").endswith("kontakt") else 1,
            str(row.get("kind") or ""),
            str(row.get("entity_id") or ""),
        )
    )
    return out
