"""Prio-1 exact-email SQL lookup for mail identity matching.

Single UNION query across contact + entity email columns.
Heuristic/token matching in ``email_bool`` / ``identity_fallback`` is edge-case only.
"""
from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.contractor import Contractor
from app.models.contractor_contact import ContractorContact
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.models.finanzen import Finanzamt, FinanzamtContact
from app.models.mandant import Mandant
from app.models.mandant_contact import MandantContact
from app.models.other_contact import OtherContact
from app.models.supplier import Supplier
from app.models.supplier_contact import SupplierContact

_EMAIL_UNION_SQL = text(
    """
    WITH u AS (
        SELECT 'mandant_contacts' AS source_table, id AS row_id, lower(trim(email)) AS email
        FROM mandant_contacts
        WHERE deleted_at IS NULL AND email IS NOT NULL AND trim(email) <> ''

        UNION ALL
        SELECT 'mandant_contacts', id, lower(trim(alias))
        FROM mandant_contacts, unnest(coalesce(email_aliases, ARRAY[]::varchar[])) AS alias
        WHERE deleted_at IS NULL AND alias IS NOT NULL AND trim(alias) <> ''

        UNION ALL
        SELECT 'customer_contacts', id, lower(trim(email))
        FROM customer_contacts
        WHERE deleted_at IS NULL AND email IS NOT NULL AND trim(email) <> ''

        UNION ALL
        SELECT 'contractor_contacts', id, lower(trim(email))
        FROM contractor_contacts
        WHERE deleted_at IS NULL AND email IS NOT NULL AND trim(email) <> ''

        UNION ALL
        SELECT 'supplier_contacts', id, lower(trim(email))
        FROM supplier_contacts
        WHERE deleted_at IS NULL AND email IS NOT NULL AND trim(email) <> ''

        UNION ALL
        SELECT 'customers', id, lower(trim(customer_email))
        FROM customers
        WHERE deleted_at IS NULL AND customer_email IS NOT NULL AND trim(customer_email) <> ''

        UNION ALL
        SELECT 'suppliers', id, lower(trim(email))
        FROM suppliers
        WHERE deleted_at IS NULL AND email IS NOT NULL AND trim(email) <> ''

        UNION ALL
        SELECT 'contractors', id, lower(trim(contractor_email))
        FROM contractors
        WHERE deleted_at IS NULL AND contractor_email IS NOT NULL AND trim(contractor_email) <> ''

        UNION ALL
        SELECT 'contractors', id, lower(trim(contractor_email_alt_1))
        FROM contractors
        WHERE deleted_at IS NULL AND contractor_email_alt_1 IS NOT NULL AND trim(contractor_email_alt_1) <> ''

        UNION ALL
        SELECT 'contractors', id, lower(trim(contractor_email_alt_2))
        FROM contractors
        WHERE deleted_at IS NULL AND contractor_email_alt_2 IS NOT NULL AND trim(contractor_email_alt_2) <> ''

        UNION ALL
        SELECT 'finanzamt', id, lower(trim(email))
        FROM finanzamt
        WHERE deleted_at IS NULL AND email IS NOT NULL AND trim(email) <> ''

        UNION ALL
        SELECT 'finanzamt_contacts', id, lower(trim(email))
        FROM finanzamt_contacts
        WHERE deleted_at IS NULL AND active = true AND email IS NOT NULL AND trim(email) <> ''

        UNION ALL
        SELECT 'other_contacts', id, lower(trim(email))
        FROM other_contacts
        WHERE deleted_at IS NULL AND active = true AND trim(email) <> ''

        UNION ALL
        -- Generic per-entity matching emails (entity_emails). Map each row to its canonical
        -- entity source table so the existing hydrate/candidate logic resolves it unchanged.
        -- Mandant/other owner kinds are matched via their contact tables, so they are excluded
        -- here to avoid introducing a new direct-entity code path.
        SELECT CASE
            WHEN lower(owner_kind) IN ('subunternehmer', 'contractor') THEN 'contractors'
            WHEN lower(owner_kind) IN ('lieferant', 'supplier') THEN 'suppliers'
            WHEN lower(owner_kind) IN ('kunde', 'customer') THEN 'customers'
            WHEN lower(owner_kind) = 'finanzamt' THEN 'finanzamt'
        END AS source_table,
        owner_id, lower(trim(email))
        FROM entity_emails
        WHERE deleted_at IS NULL AND use_for_matching = true
            AND email IS NOT NULL AND trim(email) <> ''
            AND lower(owner_kind) IN (
                'subunternehmer', 'contractor', 'lieferant', 'supplier',
                'kunde', 'customer', 'finanzamt'
            )
    )
    SELECT source_table, row_id, email FROM u WHERE email = lower(trim(:probe))
    """
)

_SOURCE_TABLE_KIND = {
    "mandant_contacts": "mandantkontakt",
    "customer_contacts": "kundenkontakt",
    "contractor_contacts": "subunternehmerkontakt",
    "supplier_contacts": "lieferantenkontakt",
    "finanzamt_contacts": "finanzamtkontakt",
    "finanzamt": "finanzamt",
    "customers": "kunde",
    "suppliers": "lieferant",
    "contractors": "subunternehmer",
    "other_contacts": "other_contact",
}

_CONTACT_SOURCE_TABLES = frozenset(
    {
        "mandant_contacts",
        "customer_contacts",
        "contractor_contacts",
        "supplier_contacts",
        "finanzamt_contacts",
    }
)


def _norm_email(email: str | None) -> str:
    return str(email or "").strip().lower()


def _contact_label(first_name: str | None, last_name: str | None, parent_label: str | None = None) -> str:
    label = f"{last_name or ''}, {first_name or ''}".strip(", ")
    if parent_label:
        label = f"{label} ({parent_label})".strip()
    return label or ""


def _finanzamt_contact_label(
    office_name: str | None,
    clerk_name: str | None,
    *,
    parent_label: str | None = None,
) -> str:
    office = str(office_name or "").strip()
    clerk = str(clerk_name or "").strip()
    if clerk and office:
        label = f"{clerk} ({office})"
    else:
        label = office or clerk
    if parent_label and label:
        label = f"{label} ({parent_label})".strip()
    return label or ""


def _row_to_dict(row: Any) -> dict[str, Any]:
    return {
        "source_table": str(row.source_table or ""),
        "row_id": str(row.row_id or ""),
        "email": str(row.email or ""),
    }


def lookup_email_hits(db: Session, email: str) -> list[dict[str, Any]]:
    """Return raw UNION hits: source_table, row_id, email."""
    probe = _norm_email(email)
    if not probe:
        return []
    rows = db.execute(_EMAIL_UNION_SQL, {"probe": probe}).all()
    return [_row_to_dict(row) for row in rows]


def lookup_email_hits_for_emails(db: Session, emails: list[str]) -> list[dict[str, Any]]:
    """Probe multiple emails; dedupe by (source_table, row_id)."""
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    seen_probes: set[str] = set()
    for raw in emails:
        probe = _norm_email(raw)
        if not probe or probe in seen_probes:
            continue
        seen_probes.add(probe)
        for hit in lookup_email_hits(db, probe):
            key = (str(hit.get("source_table") or ""), str(hit.get("row_id") or ""))
            if key not in merged:
                merged[key] = hit
    return list(merged.values())


def _entity_family_key_from_hit(hit: dict[str, Any], candidate: dict[str, Any]) -> tuple[str, str]:
    kind = str(candidate.get("kind") or "")
    if kind in {
        "kundenkontakt",
        "subunternehmerkontakt",
        "lieferantenkontakt",
        "mandantkontakt",
        "finanzamtkontakt",
    }:
        parent_kind = str(candidate.get("parent_entity_kind") or kind)
        parent_id = str(candidate.get("parent_entity_id") or candidate.get("entity_id") or "")
        return parent_kind, parent_id
    if kind == "finanzamt":
        return "mandant", str(candidate.get("parent_entity_id") or "")
    if kind == "other_contact":
        return "other_contact", str(candidate.get("entity_id") or hit.get("row_id") or "")
    return kind, str(candidate.get("entity_id") or hit.get("row_id") or "")


def p1_gate(hits: list[dict[str, Any]], candidates: list[dict[str, Any]]) -> Literal["none", "single", "multiple"]:
    if not hits or not candidates:
        return "none"
    families: set[tuple[str, str]] = set()
    for hit, cand in zip(hits, candidates):
        key = _entity_family_key_from_hit(hit, cand)
        if key[1]:
            families.add(key)
    if not families:
        return "none"
    if len(families) == 1:
        return "single"
    return "multiple"


def _serialize_row(obj: Any) -> dict[str, Any]:
    if obj is None:
        return {}
    data: dict[str, Any] = {}
    for col in obj.__table__.columns:
        val = getattr(obj, col.name, None)
        if val is None:
            continue
        if isinstance(val, UUID):
            data[col.name] = str(val)
        elif isinstance(val, (str, int, float, bool)):
            data[col.name] = val
        else:
            data[col.name] = str(val)
    return data


def hydrate_identity_match_basis(db: Session, hit: dict[str, Any], *, probe_email: str | None = None) -> dict[str, Any]:
    """Load entity + contact fields for one UNION hit."""
    source_table = str(hit.get("source_table") or "")
    row_id = str(hit.get("row_id") or "")
    basis: dict[str, Any] = {
        "source_table": source_table,
        "row_id": row_id,
        "probe_email": _norm_email(probe_email) or str(hit.get("email") or ""),
        "entity": {},
        "contact": {},
    }
    try:
        row_uuid = UUID(row_id)
    except (ValueError, TypeError):
        return basis

    if source_table == "mandant_contacts":
        contact = db.get(MandantContact, row_uuid)
        if contact and contact.deleted_at is None:
            basis["contact"] = _serialize_row(contact)
            parent = db.get(Mandant, contact.mandant_id)
            if parent and parent.deleted_at is None:
                basis["entity"] = {"kind": "mandant", "id": str(parent.id), **_serialize_row(parent)}
    elif source_table == "customer_contacts":
        contact = db.get(CustomerContact, row_uuid)
        if contact and contact.deleted_at is None:
            basis["contact"] = _serialize_row(contact)
            parent = db.get(Customer, contact.customer_id)
            if parent and parent.deleted_at is None:
                basis["entity"] = {"kind": "kunde", "id": str(parent.id), **_serialize_row(parent)}
    elif source_table == "contractor_contacts":
        contact = db.get(ContractorContact, row_uuid)
        if contact and contact.deleted_at is None:
            basis["contact"] = _serialize_row(contact)
            parent = db.get(Contractor, contact.contractor_id)
            if parent and parent.deleted_at is None:
                basis["entity"] = {"kind": "subunternehmer", "id": str(parent.id), **_serialize_row(parent)}
    elif source_table == "supplier_contacts":
        contact = db.get(SupplierContact, row_uuid)
        if contact and contact.deleted_at is None:
            basis["contact"] = _serialize_row(contact)
            parent = db.get(Supplier, contact.supplier_id)
            if parent and parent.deleted_at is None:
                basis["entity"] = {"kind": "lieferant", "id": str(parent.id), **_serialize_row(parent)}
    elif source_table == "finanzamt_contacts":
        contact = db.get(FinanzamtContact, row_uuid)
        if contact and contact.deleted_at is None and contact.active:
            basis["contact"] = _serialize_row(contact)
            office = db.get(Finanzamt, contact.finanzamt_id)
            if office and office.deleted_at is None:
                basis["office"] = {"kind": "finanzamt", "id": str(office.id), **_serialize_row(office)}
                parent = db.get(Mandant, office.mandant_id)
                if parent and parent.deleted_at is None:
                    basis["entity"] = {"kind": "mandant", "id": str(parent.id), **_serialize_row(parent)}
    elif source_table == "finanzamt":
        office = db.get(Finanzamt, row_uuid)
        if office and office.deleted_at is None:
            basis["office"] = {"kind": "finanzamt", "id": str(office.id), **_serialize_row(office)}
            parent = db.get(Mandant, office.mandant_id)
            if parent and parent.deleted_at is None:
                basis["entity"] = {"kind": "mandant", "id": str(parent.id), **_serialize_row(parent)}
    elif source_table == "customers":
        parent = db.get(Customer, row_uuid)
        if parent and parent.deleted_at is None:
            basis["entity"] = {"kind": "kunde", "id": str(parent.id), **_serialize_row(parent)}
    elif source_table == "suppliers":
        parent = db.get(Supplier, row_uuid)
        if parent and parent.deleted_at is None:
            basis["entity"] = {"kind": "lieferant", "id": str(parent.id), **_serialize_row(parent)}
    elif source_table == "contractors":
        parent = db.get(Contractor, row_uuid)
        if parent and parent.deleted_at is None:
            basis["entity"] = {"kind": "subunternehmer", "id": str(parent.id), **_serialize_row(parent)}
    elif source_table == "other_contacts":
        contact = db.get(OtherContact, row_uuid)
        if contact and contact.deleted_at is None:
            basis["contact"] = _serialize_row(contact)
            basis["entity"] = {"kind": "other_contact", "id": str(contact.id)}

    return basis


def map_hit_to_candidate(db: Session, hit: dict[str, Any], *, probe_email: str | None = None) -> dict[str, Any]:
    """Map one UNION hit to legacy candidate shape for stage apply + fallback."""
    basis = hydrate_identity_match_basis(db, hit, probe_email=probe_email)
    source_table = str(hit.get("source_table") or "")
    row_id = str(hit.get("row_id") or "")
    kind = _SOURCE_TABLE_KIND.get(source_table, "unknown")
    entity = dict(basis.get("entity") or {})
    contact = dict(basis.get("contact") or {})
    office = dict(basis.get("office") or {})
    parent_entity_id: str | None = None
    parent_entity_kind: str | None = None
    label = row_id

    if source_table in _CONTACT_SOURCE_TABLES:
        parent_entity_id = str(entity.get("id") or "") or None
        parent_entity_kind = str(entity.get("kind") or "") or None
        parent_label = ""
        if kind == "mandantkontakt":
            parent_label = str(entity.get("company_name") or "")
        elif kind == "kundenkontakt":
            parent_label = str(entity.get("company_name") or "")
        elif kind == "subunternehmerkontakt":
            parent_label = f"{entity.get('contractor_name') or ''} {entity.get('contractor_first_name') or ''}".strip()
        elif kind == "lieferantenkontakt":
            parent_label = str(entity.get("name") or "")
        elif kind == "finanzamtkontakt":
            parent_label = str(office.get("name") or office.get("company") or entity.get("company_name") or "")
            label = _contact_label(
                str(contact.get("first_name") or "") or None,
                str(contact.get("last_name") or "") or None,
                parent_label or None,
            )
        if kind != "finanzamtkontakt":
            label = _contact_label(
                str(contact.get("first_name") or "") or None,
                str(contact.get("last_name") or "") or None,
                parent_label or None,
            )
    elif kind == "finanzamt":
        parent_entity_id = str(entity.get("id") or "") or None
        parent_entity_kind = "mandant"
        label = str(office.get("name") or office.get("company") or row_id)
    elif kind == "kunde":
        label = str(entity.get("company_name") or row_id)
    elif kind == "lieferant":
        label = str(entity.get("name") or row_id)
    elif kind == "subunternehmer":
        label = f"{entity.get('contractor_name') or ''} {entity.get('contractor_first_name') or ''}".strip() or row_id
    elif kind == "other_contact":
        label = str(contact.get("contact_label") or contact.get("firma") or contact.get("email") or row_id)

    return {
        "kind": kind,
        "entity_id": row_id,
        "label": label,
        "score": 1.0,
        "source": "exact_email",
        "reason": f"identity_email_union_{source_table}",
        "parent_entity_id": parent_entity_id,
        "parent_entity_kind": parent_entity_kind,
        "source_table": source_table,
        "identity_match_basis": basis,
    }


def map_hits_to_candidates(
    db: Session,
    hits: list[dict[str, Any]],
    *,
    probe_email: str | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for hit in hits:
        out.append(map_hit_to_candidate(db, hit, probe_email=probe_email))
    out.sort(
        key=lambda row: (
            0 if str(row.get("kind") or "").endswith("kontakt") else 1,
            str(row.get("kind") or ""),
            str(row.get("entity_id") or ""),
        )
    )
    return out


def lookup_identity_candidates_by_email(db: Session, email: str) -> list[dict[str, Any]]:
    """Compatibility wrapper: UNION hits mapped to candidate dicts."""
    hits = lookup_email_hits(db, email)
    return map_hits_to_candidates(db, hits, probe_email=email)


def lookup_identity_candidates_by_emails(db: Session, emails: list[str]) -> list[dict[str, Any]]:
    """Probe counterparty emails; return deduped exact-email candidates."""
    hits = lookup_email_hits_for_emails(db, emails)
    probe = _norm_email(emails[0]) if emails else ""
    return map_hits_to_candidates(db, hits, probe_email=probe or None)
