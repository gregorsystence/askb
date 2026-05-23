"""Ordered edge-case identity fallback when P1 exact-email lookup returns nothing."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.contractor import Contractor
from app.models.contractor_contact import ContractorContact
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.models.mandant import Mandant
from app.models.mandant_contact import MandantContact
from app.models.supplier import Supplier
from app.models.supplier_contact import SupplierContact

CONTACT_KINDS = frozenset(
    {"kundenkontakt", "subunternehmerkontakt", "lieferantenkontakt", "mandantkontakt"}
)

INVOICE_CLASSIFICATIONS = frozenset(
    {"subcontractor_invoice", "subcontractor_timesheet", "supplier_invoice"}
)

SIGNATURE_MARKERS = (
    "mit freundlichen grüßen",
    "mit freundlichen gruessen",
    "freundliche grüße",
    "freundliche gruesse",
    "liebe grüße",
    "liebe gruesse",
    "best regards",
    "kind regards",
    "many thanks",
    "viele grüße",
    "viele gruesse",
    "pozdrawiam",
)


@dataclass
class IdentityFallbackResult:
    candidates: list[dict[str, Any]] = field(default_factory=list)
    matchtype: str = "unknown"
    needs_review: bool = True
    contact_create_suggested: bool = False
    enrichment_forms: list[dict[str, Any]] = field(default_factory=list)
    commit_eligible: bool = False
    suggested_entity_kind: str | None = None
    suggested_entity_id: str | None = None
    suggested_entity_label: str | None = None
    suggested_contact_label: str | None = None
    reason: str = "identity_fallback_none"


def _candidate(
    *,
    kind: str,
    entity_id: str,
    label: str,
    score: float,
    source: str,
    reason: str,
    parent_entity_id: str | None = None,
    parent_entity_kind: str | None = None,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "entity_id": entity_id,
        "label": label,
        "score": round(float(score), 3),
        "source": source,
        "reason": reason,
        "parent_entity_id": parent_entity_id,
        "parent_entity_kind": parent_entity_kind,
    }


def extract_signature_block(text: str | None) -> str | None:
    if not text:
        return None
    raw = str(text).strip()
    if not raw:
        return None
    low = raw.lower()
    for marker in SIGNATURE_MARKERS:
        idx = low.rfind(marker)
        if idx >= 0:
            return raw[idx:][:1200]
    if len(raw) > 300:
        return raw[-300:]
    return raw


def parse_local_part_names(email: str | None) -> tuple[str | None, str | None]:
    raw = str(email or "").strip().lower()
    if "@" not in raw:
        return None, None
    local = raw.split("@", 1)[0]
    if not local:
        return None, None
    parts: list[str] = []
    for chunk in re.split(r"[._+\-]+", local):
        token = chunk.strip()
        if len(token) >= 2 and token not in {"info", "mail", "office", "kontakt", "noreply", "no-reply"}:
            parts.append(token)
    if len(parts) >= 2:
        first = parts[0].capitalize()
        last = " ".join(p.capitalize() for p in parts[1:])
        return first, last
    if len(parts) == 1 and len(parts[0]) >= 4:
        return None, parts[0].capitalize()
    return None, None


def parse_signature_name(signature_text: str | None) -> tuple[str | None, str | None]:
    block = extract_signature_block(signature_text)
    if not block:
        return None, None
    lines = [ln.strip() for ln in re.split(r"[\r\n]+", block) if ln.strip()]
    for line in reversed(lines[-6:]):
        if len(line) > 80:
            continue
        if re.search(r"@|https?://|tel\.|phone|\+49|\+\d{2}", line, flags=re.I):
            continue
        if re.search(r"(gmbh|ag|kg|gbr|ltd|inc|sp\.?\s*z\.?\s*o\.?\s*o\.?)", line, flags=re.I):
            continue
        comma = re.match(r"^([A-Za-zÄÖÜäöüß\-]+),\s*([A-Za-zÄÖÜäöüß\-]+)$", line)
        if comma:
            return comma.group(2).strip(), comma.group(1).strip()
        tokens = [t for t in re.split(r"\s+", line) if t]
        if 2 <= len(tokens) <= 4 and all(re.match(r"^[A-Za-zÄÖÜäöüß\-'.]+$", t) for t in tokens):
            return tokens[0], " ".join(tokens[1:])
    return None, None


def _mail_utils():
    from app.services.matchers import email_bool as eb

    return eb


def _domain_entity_hits(db: Session, domain: str) -> list[dict[str, Any]]:
    eb = _mail_utils()
    if not domain or eb.is_generic_email_domain(domain):
        return []
    hits: list[dict[str, Any]] = []
    for row in db.scalars(select(Customer).where(Customer.deleted_at.is_(None))).all():
        registered = str(getattr(row, "customer_domain", None) or "").strip().lower()
        if registered and eb.email_domains_match(domain, registered):
            hits.append(
                _candidate(
                    kind="kunde",
                    entity_id=str(row.id),
                    label=str(row.company_name or row.id),
                    score=0.75,
                    source="domain",
                    reason="identity_fallback_domain_kunde",
                )
            )
    for row in db.scalars(select(Mandant).where(Mandant.deleted_at.is_(None))).all():
        registered = str(getattr(row, "email_domain", None) or "").strip().lower()
        if registered and eb.email_domains_match(domain, registered):
            hits.append(
                _candidate(
                    kind="mandant",
                    entity_id=str(row.id),
                    label=str(row.company_name or row.id),
                    score=0.75,
                    source="domain",
                    reason="identity_fallback_domain_mandant",
                )
            )
    for row in db.scalars(select(Supplier).where(Supplier.deleted_at.is_(None))).all():
        registered = str(getattr(row, "email_domain", None) or "").strip().lower()
        if registered and eb.email_domains_match(domain, registered):
            hits.append(
                _candidate(
                    kind="lieferant",
                    entity_id=str(row.id),
                    label=str(row.name or row.id),
                    score=0.75,
                    source="domain",
                    reason="identity_fallback_domain_lieferant",
                )
            )
    return hits


def _contact_name_match(
    db: Session,
    *,
    entity_kind: str,
    entity_id: str,
    first_name: str | None,
    last_name: str | None,
) -> dict[str, Any] | None:
    if not last_name and not first_name:
        return None
    model_map = {
        "kunde": (CustomerContact, "customer_id", "kundenkontakt"),
        "mandant": (MandantContact, "mandant_id", "mandantkontakt"),
        "lieferant": (SupplierContact, "supplier_id", "lieferantenkontakt"),
        "subunternehmer": (ContractorContact, "contractor_id", "subunternehmerkontakt"),
    }
    entry = model_map.get(entity_kind)
    if not entry:
        return None
    model, fk_field, kind = entry
    rows = db.scalars(
        select(model).where(getattr(model, fk_field) == entity_id, model.deleted_at.is_(None))
    ).all()
    eb = _mail_utils()
    last_norm = eb.normalize_token(last_name)
    first_norm = eb.normalize_token(first_name)
    for row in rows:
        row_last = eb.normalize_token(row.last_name)
        row_first = eb.normalize_token(row.first_name)
        if last_norm and row_last == last_norm and (not first_norm or row_first == first_norm):
            label = f"{row.last_name or ''}, {row.first_name or ''}".strip(", ")
            return _candidate(
                kind=kind,
                entity_id=str(row.id),
                label=label or str(row.id),
                score=0.72,
                source="name_pattern",
                reason="identity_fallback_localpart_contact",
                parent_entity_id=entity_id,
                parent_entity_kind=entity_kind,
            )
    return None


def load_email_entity_bindings(db: Session, *, email: str) -> list[dict[str, Any]]:
    """Bindings for duplicate-email edge case (E4)."""
    probe = str(email or "").strip().lower()
    if not probe:
        return []
    from app.services.matchers.identity_email_lookup import lookup_identity_candidates_by_email

    return lookup_identity_candidates_by_email(db, probe)


def detect_duplicate_email_bindings(bindings: list[dict[str, Any]]) -> bool:
    contacts = [b for b in bindings if str(b.get("kind") or "") in CONTACT_KINDS]
    entity_keys = set()
    for row in bindings:
        kind = str(row.get("kind") or "")
        if kind in CONTACT_KINDS:
            entity_keys.add((str(row.get("parent_entity_kind") or ""), str(row.get("parent_entity_id") or "")))
        else:
            entity_keys.add((kind, str(row.get("entity_id") or "")))
    entity_keys.discard(("", ""))
    return len(contacts) >= 2 or len(entity_keys) >= 2


def fallback_duplicate_email(
    db: Session,
    *,
    probe_email: str,
    classification: str | None,
    subject: str | None,
    body_preview: str | None,
    attachment_names: list[str],
) -> IdentityFallbackResult | None:
    bindings = load_email_entity_bindings(db, email=probe_email)
    if not detect_duplicate_email_bindings(bindings):
        return None
    target_kind = {
        "subcontractor_invoice": "subunternehmer",
        "subcontractor_timesheet": "subunternehmer",
        "supplier_invoice": "lieferant",
    }.get(str(classification or "").strip())
    pool = [
        b
        for b in bindings
        if not target_kind
        or str(b.get("kind") or "") == target_kind
        or str(b.get("parent_entity_kind") or "") == target_kind
    ]
    if not pool:
        pool = bindings
    eb = _mail_utils()
    blob = eb.build_matching_token_blob(
        sender_email=None,
        sender_name=None,
        subject=subject,
        body_preview=body_preview,
        signature_text=None,
        attachment_names=attachment_names,
    )
    normalized_blob = eb.normalize_token(blob)
    scored: list[tuple[float, dict[str, Any]]] = []
    for row in pool:
        label = str(row.get("label") or "")
        tokens = [eb.normalize_token(part) for part in re.split(r"[\s,()]+", label) if len(eb.normalize_token(part)) >= 4]
        matched = sum(1 for token in tokens if token in normalized_blob)
        if matched <= 0 and len(pool) > 1:
            continue
        score = 0.68 if matched else 0.55
        scored.append((score + 0.04 * matched, row))
    if not scored and pool:
        scored = [(0.55, pool[0])]
    if not scored:
        return None
    scored.sort(key=lambda item: -item[0])
    best_score, best = scored[0]
    return IdentityFallbackResult(
        candidates=[best],
        matchtype="duplicate_email",
        needs_review=True,
        contact_create_suggested=bool(str(best.get("kind") or "") in CONTACT_KINDS),
        reason=str(best.get("reason") or "identity_fallback_duplicate_email"),
        suggested_entity_kind=str(best.get("parent_entity_kind") or best.get("kind") or "unknown"),
        suggested_entity_id=str(best.get("parent_entity_id") or best.get("entity_id") or "") or None,
        suggested_entity_label=str(best.get("label") or "") or None,
    )


def fallback_subject_entity(
    db: Session,
    *,
    subject: str | None,
    attachment_names: list[str],
    classification: str | None,
) -> IdentityFallbackResult | None:
    code = str(classification or "").strip()
    if code not in INVOICE_CLASSIFICATIONS:
        return None
    eb = _mail_utils()
    blob = eb.build_matching_token_blob(
        sender_email=None,
        sender_name=None,
        subject=subject,
        body_preview=None,
        signature_text=None,
        attachment_names=attachment_names,
    )
    normalized_blob = eb.normalize_token(blob)
    if not normalized_blob:
        return None
    rows: list[tuple[str, str, str, list[str | None]]] = []
    if code in {"subcontractor_invoice", "subcontractor_timesheet"}:
        for row in db.scalars(select(Contractor).where(Contractor.deleted_at.is_(None))).all():
            rows.append(("subunternehmer", str(row.id), str(row.contractor_name or row.id), [row.contractor_name, row.contractor_first_name]))
    elif code == "supplier_invoice":
        for row in db.scalars(select(Supplier).where(Supplier.deleted_at.is_(None))).all():
            rows.append(("lieferant", str(row.id), str(row.name or row.id), [row.name, row.name_normalized]))
    scored: list[tuple[int, dict[str, Any]]] = []
    for kind, entity_id, label, keys in rows:
        matched = sum(
            1
            for key in keys
            if key and len(eb.normalize_token(str(key))) >= 4 and eb.normalize_token(str(key)) in normalized_blob
        )
        if matched <= 0:
            continue
        scored.append(
            (
                matched,
                _candidate(
                    kind=kind,
                    entity_id=entity_id,
                    label=label,
                    score=min(0.65, 0.42 + 0.08 * matched),
                    source="subject_pattern",
                    reason="identity_fallback_subject_pattern",
                ),
            )
        )
    if not scored:
        return None
    scored.sort(key=lambda item: -item[0])
    best = scored[0][1]
    return IdentityFallbackResult(
        candidates=[best],
        matchtype="subject_pattern",
        needs_review=True,
        reason=str(best.get("reason") or "identity_fallback_subject_pattern"),
        suggested_entity_kind=str(best.get("kind") or "unknown"),
        suggested_entity_id=str(best.get("entity_id") or "") or None,
        suggested_entity_label=str(best.get("label") or "") or None,
    )


def _build_contact_form(entity_kind: str, entity_id: str, *, prefill: dict[str, Any]) -> dict[str, Any]:
    return {
        "form_code": "add_contact_data",
        "status": "pending_review",
        "prefill": {
            "owner_kind": entity_kind,
            "owner_id": entity_id,
            **prefill,
        },
    }


def _build_entity_form(*, prefill: dict[str, Any]) -> dict[str, Any]:
    return {
        "form_code": "add_entity_from_mail",
        "status": "pending_review",
        "prefill": prefill,
    }


def run_identity_fallback(
    db: Session,
    *,
    probe_email: str | None,
    sender_name: str | None = None,
    subject: str | None = None,
    body_preview: str | None = None,
    signature_text: str | None = None,
    attachment_names: list[str] | None = None,
    classification: str | None = None,
) -> IdentityFallbackResult | None:
    """Run ordered fallback chain E1–E6. Always returns needs_review suggestions."""
    eb = _mail_utils()
    email = str(probe_email or "").strip().lower()
    if not email:
        return None
    domain = eb.extract_email_domain(email)
    first_name, last_name = parse_local_part_names(email)
    if not first_name and not last_name:
        sig_first, sig_last = parse_signature_name(signature_text or body_preview)
        first_name = first_name or sig_first
        last_name = last_name or sig_last
    if not first_name and not last_name and sender_name:
        tokens = [t for t in re.split(r"[\s,]+", str(sender_name).strip()) if t]
        if len(tokens) >= 2:
            first_name, last_name = tokens[0], " ".join(tokens[1:])
        elif len(tokens) == 1:
            last_name = tokens[0]

    # E1 domain match
    domain_hits = _domain_entity_hits(db, domain or "")
    if domain_hits:
        best = domain_hits[0]
        entity_kind = str(best.get("kind") or "unknown")
        entity_id = str(best.get("entity_id") or "")
        contact_hit = _contact_name_match(
            db,
            entity_kind=entity_kind,
            entity_id=entity_id,
            first_name=first_name,
            last_name=last_name,
        )
        forms: list[dict[str, Any]] = []
        contact_label = " ".join(x for x in [first_name, last_name] if x).strip()
        if contact_hit:
            candidates = [contact_hit, best]
            matchtype = "domain_contact_suggested"
        else:
            candidates = [best]
            matchtype = "domain_suggested"
            forms.append(
                _build_contact_form(
                    entity_kind,
                    entity_id,
                    prefill={
                        "firstname": first_name or "",
                        "lastname": last_name or "",
                        "email": email,
                    },
                )
            )
        return IdentityFallbackResult(
            candidates=candidates,
            matchtype=matchtype,
            needs_review=True,
            contact_create_suggested=True,
            enrichment_forms=forms,
            commit_eligible=False,
            suggested_entity_kind=entity_kind,
            suggested_entity_id=entity_id,
            suggested_entity_label=str(best.get("label") or "") or None,
            suggested_contact_label=contact_label or None,
            reason=str(best.get("reason") or "identity_fallback_domain"),
        )

    # E2 local-part name only (webmail / unknown domain) — entity form suggestion
    if first_name or last_name:
        contact_label = " ".join(x for x in [first_name, last_name] if x).strip()
        return IdentityFallbackResult(
            candidates=[],
            matchtype="signature_suggested",
            needs_review=True,
            contact_create_suggested=True,
            enrichment_forms=[
                _build_entity_form(
                    prefill={
                        "entity_kind": "kunde",
                        "company_name": "",
                        "contact_firstname": first_name or "",
                        "contact_lastname": last_name or "",
                        "email": email,
                    }
                )
            ],
            suggested_contact_label=contact_label or None,
            reason="identity_fallback_name_only",
        )

    # E4 duplicate email
    dup = fallback_duplicate_email(
        db,
        probe_email=email,
        classification=classification,
        subject=subject,
        body_preview=body_preview,
        attachment_names=list(attachment_names or []),
    )
    if dup:
        return dup

    # E5 subject pattern (when classification known)
    subj = fallback_subject_entity(
        db,
        subject=subject,
        attachment_names=list(attachment_names or []),
        classification=classification,
    )
    if subj:
        return subj

    return IdentityFallbackResult(
        candidates=[],
        matchtype="unknown",
        needs_review=True,
        enrichment_forms=[
            _build_entity_form(
                prefill={
                    "entity_kind": "kunde",
                    "company_name": "",
                    "contact_firstname": first_name or "",
                    "contact_lastname": last_name or "",
                    "email": email,
                }
            )
        ],
        reason="identity_fallback_unknown",
    )


def score_research_token_hits(
    *,
    token_blob: str,
    records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Lightweight token scorer for research UI only (no identity auto-match)."""
    from app.services.matchers.email_bool import normalize_token

    normalized_blob = normalize_token(token_blob)
    if not normalized_blob:
        return []
    scored: list[dict[str, Any]] = []
    for record in records:
        entity_id = str(record.get("entity_id") or "").strip()
        if not entity_id:
            continue
        matched: list[str] = []
        for key in list(record.get("keys") or []):
            token = normalize_token(str(key or ""))
            if len(token) >= 4 and token in normalized_blob:
                matched.append(token)
        if not matched:
            continue
        score = min(0.88, 0.42 + 0.08 * len(matched))
        scored.append(
            {
                "entity_id": entity_id,
                "label": str(record.get("label") or entity_id),
                "confidence": score,
                "reason": "research_token_match",
            }
        )
    scored.sort(key=lambda row: -float(row.get("confidence") or 0.0))
    return scored
