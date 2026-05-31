"""Direction-aware Vertragspartner resolution for contracts.

Two buckets, decided by who is the Auftraggeber (AG):

  contractors:  ASKB is AG (Auftraggeber) -> counterparty is a Subunternehmer (AN).
                e.g. Rahmenvertrag/Werkvertrag templates ASKB issues to a subcontractor.
  customers:    a customer is AG (Exentec/IFT/BASF ...) -> ASKB is AN. Counterparty = Kunde.
                e.g. signed Werkvertrag/NDA/EHS/AGB the customer hands to ASKB.

Content-based matching reuses the invoice party helpers and fills the AG/AN party
blocks from the DB master (UUID-referenced). No vendor names are hardcoded; the only
self-reference is ASKB (own mandant), mirroring the order issuer markers.
"""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

# ASKB self-tokens (own mandant), mirrors the order issuer markers — not a vendor hardcode.
_ASKB_SELF_TOKENS = ("askb", "anlagenservice kai bischoff", "anlageservice kai bischoff", "info@askb.eu")

# Party delimiters between the two named parties ("X und Y", "X - im folgenden", "X nachfolgend").
_PARTY_DELIM_PATTERN = re.compile(
    r"\s+und\s+|\s*[-–]\s*im\s+folgenden|\s+nachfolgend|\s*[-–]\s*nachfolgend",
    re.IGNORECASE,
)
_AG_BLOCK_PATTERN = re.compile(
    r"zwischen\s+(.{3,260}?)\s+(?:nachfolgend\s+)?(?:„)?auftraggeber",
    re.IGNORECASE | re.DOTALL,
)


def _clean_block(value: str | None) -> str | None:
    if not value:
        return None
    block = re.sub(r"\s+", " ", value).strip(" ,;:\n-")
    return block or None


def _party_blocks(text: str) -> tuple[str | None, str | None]:
    """Return (party1, party2) from the 'zwischen X (und|-im folgenden) Y' preamble.

    party1 = first named party (= the Auftraggeber/principal in this corpus)."""
    anchor = re.search(r"zwischen\s+", text, re.IGNORECASE)
    if not anchor:
        return None, None
    rest = text[anchor.end() : anchor.end() + 700]
    parts = _PARTY_DELIM_PATTERN.split(rest)
    p1 = _clean_block(parts[0][:220]) if parts else None
    p2 = _clean_block(parts[1][:220]) if len(parts) > 1 else None
    return p1, p2


def detect_party_bucket(text: str, db: Session | None) -> str:
    """contractors (ASKB is AG) vs customers (ASKB is AN). Defaults to customers."""
    from app.services.matchers.contract_buzzwords import rahmenvertrag_su_markers

    low = str(text or "").lower()
    if any(marker in low for marker in rahmenvertrag_su_markers(db)):
        return "contractors"
    if "rahmenvertrag" in low and "subunternehmer" in low:
        return "contractors"
    # Explicit "Auftraggeber" label: the block before it is the AG.
    ag_match = _AG_BLOCK_PATTERN.search(low)
    if ag_match:
        ag_block = ag_match.group(1)
        return "contractors" if any(token in ag_block for token in _ASKB_SELF_TOKENS) else "customers"
    # Otherwise the FIRST named party after "zwischen" is the principal/AG.
    p1, _ = _party_blocks(low)
    ag_block = p1 or low[:160]
    if any(token in ag_block for token in _ASKB_SELF_TOKENS):
        return "contractors"
    return "customers"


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


def resolve_contract_parties(db: Session | None, *, text: str, party_bucket: str | None = None) -> dict:
    """Resolve mandant + counterparty (kunde/subunternehmer) and fill AG/AN blocks
    from DB master (UUID-referenced)."""
    result: dict = {
        "party_bucket": party_bucket,
        "mandant_id": None,
        "sender_type": None,
        "sender_reference_id": None,
        "customer_id": None,
        "contractor_id": None,
        "auftraggeber": {},
        "auftragnehmer": {},
        "nodes": [],
        "notes_meta": {},
    }
    blob = str(text or "")
    if db is None or not blob.strip():
        return result
    if party_bucket is None:
        party_bucket = detect_party_bucket(blob, db)
        result["party_bucket"] = party_bucket

    from app.services.matchers.invoice_bool import (
        find_best_contractor_by_invoice_text,
        find_best_customer_by_invoice_text,
        find_best_mandant_by_invoice_text,
        load_entity_master_prefill,
    )

    party1, party2 = _party_blocks(blob)

    if party_bucket == "contractors":
        # ASKB is AG (party1), Subunternehmer is AN (party2).
        mandant_text = party1 or blob
        counterparty_text = party2 or blob
        mandant, mandant_meta = find_best_mandant_by_invoice_text(db, invoice_text=mandant_text)
        if mandant is not None:
            result["mandant_id"] = str(mandant.id)
            result["nodes"].append(
                ("contract_mandant_match", float(mandant_meta.get("score") or 0.7), str(getattr(mandant, "company_name", None) or mandant.id))
            )
        contractor, contractor_meta = find_best_contractor_by_invoice_text(db, invoice_text=counterparty_text)
        if contractor is not None:
            result["contractor_id"] = str(contractor.id)
            result["sender_type"] = "subunternehmer"
            result["sender_reference_id"] = str(contractor.id)
            label = (
                getattr(contractor, "contractor_name", None)
                or getattr(contractor, "contractor_company", None)
                or contractor.id
            )
            result["nodes"].append(("contract_subcontractor_match", float(contractor_meta.get("score") or 0.7), str(label)))
    else:
        # Customer is AG (party1), ASKB is AN (party2).
        customer_text = party1 or blob
        mandant_text = party2 or blob
        customer, customer_meta = find_best_customer_by_invoice_text(db, invoice_text=customer_text)
        if customer is not None:
            result["customer_id"] = str(customer.id)
            result["sender_type"] = "kunde"
            result["sender_reference_id"] = str(customer.id)
            result["nodes"].append(
                ("contract_customer_match", float(customer_meta.get("score") or 0.65), str(getattr(customer, "company_name", None) or customer.id))
            )
        mandant, mandant_meta = find_best_mandant_by_invoice_text(db, invoice_text=mandant_text)
        if mandant is not None:
            result["mandant_id"] = str(mandant.id)
            result["nodes"].append(
                ("contract_mandant_match", float(mandant_meta.get("score") or 0.7), str(getattr(mandant, "company_name", None) or mandant.id))
            )

    # DB-fill the AG/AN display blocks (UUID-referenced master data).
    mandant_party = _mandant_party_fields(db, result["mandant_id"])
    counterparty_party = {}
    if result["sender_reference_id"] and result["sender_type"]:
        counterparty_prefill = load_entity_master_prefill(
            db, entity_kind=result["sender_type"], entity_id=result["sender_reference_id"]
        )
        counterparty_party = _sender_prefill_to_party(counterparty_prefill)

    if party_bucket == "contractors":
        result["auftraggeber"] = mandant_party        # ASKB
        result["auftragnehmer"] = counterparty_party  # Subunternehmer
    else:
        result["auftraggeber"] = counterparty_party   # Kunde
        result["auftragnehmer"] = mandant_party        # ASKB

    return result


__all__ = ["detect_party_bucket", "resolve_contract_parties"]
