"""Direction-aware Vertragspartner resolution for Bestellungen (orders).

Incoming orders (customer -> ASKB) invert the address blocks vs. outgoing orders
(ASKB -> subcontractor):

  received (incoming):  Lieferantenanschrift = ASKB (Auftragnehmer / mandant)
                        Rechnungsanschrift   = Kunde (Auftraggeber, AG, counterparty)
                        Lieferanschrift      = Baustelle (construction site)
  sent (outgoing):      Rechnungsanschrift   = ASKB (Auftraggeber, mandant)
                        Header block         = Subunternehmer (Auftragnehmer, counterparty)

Content-based matching reuses the invoice party helpers and fills the party
display blocks from the DB master (load_entity_master_prefill / Mandant master),
so the resolved entity is always referenced by UUID.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.construction_site import ConstructionSite
from app.services.matchers.order_buzzwords import (
    load_literal_buzzwords,
    order_incoming_markers,
    order_outgoing_markers,
    order_structural_markers,
)

_PARTY_KEYS = ("company", "street", "hausnr", "plz", "city", "country")


def detect_direction(text: str, db: Session | None) -> str | None:
    """Mirror of the arbitrator gate: sent (outgoing+issuer) / received (incoming
    markers OR generic order structure)."""
    low = str(text or "").lower()
    incoming = sum(1 for m in order_incoming_markers(db) if m in low)
    outgoing = sum(1 for m in order_outgoing_markers(db) if m in low)
    issuer = ("askb anlagenservice" in low) or ("info@askb.eu" in low)
    structural = sum(1 for m in order_structural_markers(db) if m in low)
    if outgoing >= 2 and issuer:
        return "sent"
    if incoming >= 1:
        return "received"
    if structural >= 2:
        return "received"
    # Specific customer-PO number formats (9-9-3 / DE-NN-NNN-NNN) are unambiguous orders.
    if re.search(r"\b(?:\d{9}-\d{9}-\d{3}|DE\d{2}-\d{3}-\d{3})\b", low):
        return "received"
    return None


def _extract_section(text: str, start_markers: list[str], end_markers: list[str]) -> str | None:
    lower = text.lower()
    start_idx = -1
    start_len = 0
    for marker in start_markers:
        token = str(marker or "").strip().lower()
        if not token:
            continue
        idx = lower.find(token)
        if idx >= 0 and (start_idx < 0 or idx < start_idx):
            start_idx = idx
            start_len = len(token)
    if start_idx < 0:
        return None
    tail = text[start_idx + start_len :]
    tail_lower = tail.lower()
    end_idx = len(tail)
    for marker in end_markers:
        token = str(marker or "").strip().lower()
        if not token:
            continue
        idx = tail_lower.find(token)
        if idx > 0:
            end_idx = min(end_idx, idx)
    block = re.sub(r"\s+", " ", tail[:end_idx]).strip(" ,;:\n")
    return block or None


def _extract_subcontractor_block(text: str) -> str | None:
    lower = text.lower()
    bestell_idx = lower.find("bestellung")
    if bestell_idx <= 0:
        return None
    header = text[:bestell_idx]
    kemberg_idx = lower.rfind("kemberg", 0, bestell_idx)
    if kemberg_idx >= 0:
        block = header[kemberg_idx + len("kemberg") :].strip()
        if block:
            return re.sub(r"\s+", " ", block).strip()
    lines = [ln.strip() for ln in header.splitlines() if ln.strip()]
    if len(lines) >= 2:
        return " ".join(lines[-4:])
    return None


def _normalize_site_token(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())


def _find_construction_site(
    db: Session,
    *,
    customer_id: str | None,
    delivery_text: str,
) -> tuple[ConstructionSite | None, dict[str, str | None]]:
    if not customer_id:
        return None, {"extracted_delivery_hint": delivery_text[:500]}
    try:
        from uuid import UUID

        customer_uuid = UUID(str(customer_id))
    except ValueError:
        return None, {"extracted_delivery_hint": delivery_text[:500]}

    sites = db.execute(
        select(ConstructionSite).where(
            ConstructionSite.customer_id == customer_uuid,
            ConstructionSite.deleted_at.is_(None),
        )
    ).scalars().all()
    if not sites:
        return None, {"extracted_delivery_hint": delivery_text[:500]}

    delivery_norm = _normalize_site_token(delivery_text)
    best: ConstructionSite | None = None
    best_score = 0
    for site in sites:
        score = 0
        name_norm = _normalize_site_token(site.name)
        addr_norm = _normalize_site_token(site.address)
        if name_norm and name_norm in delivery_norm:
            score += 4
        if addr_norm and len(addr_norm) >= 8 and addr_norm in delivery_norm:
            score += 3
        for token in re.findall(r"[a-z0-9]{5,}", delivery_norm):
            if token in name_norm or token in addr_norm:
                score += 1
        if score > best_score:
            best_score = score
            best = site
    if best is not None and best_score >= 3:
        return best, {"extracted_delivery_hint": delivery_text[:500]}
    return None, {"extracted_delivery_hint": delivery_text[:500], "suggested_construction_site": delivery_text[:500]}


def _sender_prefill_to_party(prefill: dict) -> dict:
    if not prefill:
        return {}
    return {
        "company": prefill.get("sender_company") or prefill.get("sender_name"),
        "street": prefill.get("sender_street"),
        "hausnr": prefill.get("sender_hausnr"),
        "plz": prefill.get("sender_plz"),
        "city": prefill.get("sender_city"),
        "country": prefill.get("sender_country"),
    }


def _mandant_party_fields(db: Session, mandant_id: str | None) -> dict:
    if not mandant_id:
        return {}
    from uuid import UUID

    from app.models.mandant import Mandant

    try:
        mandant = db.get(Mandant, UUID(str(mandant_id)))
    except (ValueError, TypeError):
        return {}
    if mandant is None or mandant.deleted_at is not None:
        return {}
    return {
        "company": mandant.company_name,
        "street": mandant.street,
        "hausnr": mandant.house_number,
        "plz": mandant.postal_code,
        "city": mandant.city,
        "country": mandant.country,
    }


def resolve_order_parties(db: Session | None, *, text: str, direction: str | None = None) -> dict:
    """Resolve mandant + counterparty (kunde/subunternehmer) + Baustelle and fill
    Auftraggeber/Auftragnehmer party blocks from DB master (UUID-referenced)."""
    result: dict = {
        "direction": direction,
        "mandant_id": None,
        "sender_type": None,
        "sender_reference_id": None,
        "customer_id": None,
        "contractor_id": None,
        "construction_site_id": None,
        "auftraggeber": {},
        "auftragnehmer": {},
        "nodes": [],
        "notes_meta": {},
    }
    blob = str(text or "")
    if db is None or not blob.strip():
        return result
    if direction is None:
        direction = detect_direction(blob, db)
        result["direction"] = direction

    from app.services.matchers.invoice_bool import (
        find_best_contractor_by_invoice_text,
        find_best_customer_by_invoice_text,
        find_best_mandant_by_invoice_text,
        load_entity_master_prefill,
    )

    delivery_markers = load_literal_buzzwords(db, "order_delivery_section", fallback=("lieferanschrift",))
    billing_markers = load_literal_buzzwords(db, "order_billing_section", fallback=("rechnungsanschrift",))
    end_markers = ["beschreibung", "leistungsbeschreibung", "bestellbetrag", "leistungszeitraum", "position"]
    delivery_block = _extract_section(blob, delivery_markers, billing_markers)
    billing_block = _extract_section(blob, billing_markers, end_markers)
    supplier_block = _extract_section(blob, ["lieferantenanschrift"], ["bestellung", "rechnungsanschrift"])

    # Mandant (ASKB): from supplier block on incoming, from billing block on outgoing.
    mandant_text = (supplier_block if direction == "received" else billing_block) or blob
    mandant, mandant_meta = find_best_mandant_by_invoice_text(db, invoice_text=mandant_text)
    if mandant is not None:
        result["mandant_id"] = str(mandant.id)
        result["nodes"].append(
            ("order_mandant_match", float(mandant_meta.get("score") or 0.7), str(getattr(mandant, "company_name", None) or mandant.id))
        )

    if direction == "received":
        customer, customer_meta = find_best_customer_by_invoice_text(db, invoice_text=billing_block or blob)
        if customer is not None:
            result["customer_id"] = str(customer.id)
            result["sender_type"] = "kunde"
            result["sender_reference_id"] = str(customer.id)
            result["nodes"].append(
                ("order_customer_match", float(customer_meta.get("score") or 0.65), str(getattr(customer, "company_name", None) or customer.id))
            )
        if delivery_block:
            site, site_meta = _find_construction_site(db, customer_id=result["customer_id"], delivery_text=delivery_block)
            result["notes_meta"].update({k: v for k, v in site_meta.items() if v})
            if site is not None:
                result["construction_site_id"] = str(site.id)
                result["nodes"].append(("order_construction_site_match", 0.72, str(site.name)))
    else:
        sub_block = _extract_subcontractor_block(blob) or blob
        contractor, contractor_meta = find_best_contractor_by_invoice_text(db, invoice_text=sub_block)
        if contractor is not None:
            result["contractor_id"] = str(contractor.id)
            result["sender_type"] = "subunternehmer"
            result["sender_reference_id"] = str(contractor.id)
            label = (
                getattr(contractor, "contractor_name", None)
                or getattr(contractor, "contractor_company", None)
                or contractor.id
            )
            result["nodes"].append(("subcontractor_order_match", float(contractor_meta.get("score") or 0.7), str(label)))
        if delivery_block:
            site, site_meta = _find_construction_site(db, customer_id=None, delivery_text=delivery_block)
            result["notes_meta"].update({k: v for k, v in site_meta.items() if v})
            if site is not None:
                result["construction_site_id"] = str(site.id)
                result["nodes"].append(("order_construction_site_match", 0.72, str(site.name)))
        if billing_block:
            result["notes_meta"]["extracted_billing_hint"] = billing_block[:500]

    # DB-fill the party display blocks (UUID-referenced master data).
    mandant_party = _mandant_party_fields(db, result["mandant_id"])
    counterparty_party = {}
    if result["sender_reference_id"] and result["sender_type"]:
        counterparty_prefill = load_entity_master_prefill(
            db, entity_kind=result["sender_type"], entity_id=result["sender_reference_id"]
        )
        counterparty_party = _sender_prefill_to_party(counterparty_prefill)

    if direction == "received":
        result["auftraggeber"] = counterparty_party  # Kunde
        result["auftragnehmer"] = mandant_party       # ASKB
    else:
        result["auftraggeber"] = mandant_party         # ASKB
        result["auftragnehmer"] = counterparty_party   # Subunternehmer

    return result


__all__ = ["detect_direction", "resolve_order_parties"]
