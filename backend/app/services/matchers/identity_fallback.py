"""Ordered edge-case identity fallback when P1 exact-email lookup returns nothing."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.contractor import Contractor
from app.models.contractor_contact import ContractorContact
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.models.entity_email import EntityEmail
from app.models.mandant import Mandant
from app.models.mandant_contact import MandantContact
from app.models.supplier import Supplier
from app.models.supplier_contact import SupplierContact

CONTACT_KINDS = frozenset(
    {"kundenkontakt", "subunternehmerkontakt", "lieferantenkontakt", "mandantkontakt", "finanzamtkontakt"}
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


@dataclass
class DisambiguationResult:
    winner: dict[str, Any] | None = None
    confidence: float = 0.0
    apply_eligible: bool = False
    scored: list[dict[str, Any]] = field(default_factory=list)
    reason: str = "shared_contact_disambiguation_none"
    matched_tokens: list[str] = field(default_factory=list)


_CLASSIFICATION_ENTITY_KIND = {
    "subcontractor_invoice": "subunternehmer",
    "subcontractor_timesheet": "subunternehmer",
    "supplier_invoice": "lieferant",
    "emailsuppliers": "lieferant",
    "emailcontractors": "subunternehmer",
    "email_stundenabrechnung": "subunternehmer",
}

_LIEFERANT_CONTEXT_TOKENS = (
    "ubernachtung",
    "ferienwohnung",
    "fewo",
    "reservierung",
    "unterkunft",
    "zimmer",
)
_INVOICE_CONTEXT_TOKENS = (
    "rechnung",
    "invoice",
    "faktura",
    "rechnungwiatr",
)

_ENTITY_TOKEN_FIELDS = (
    "contractor_name",
    "contractor_first_name",
    "contractor_tax_id_pl_nip",
    "contractor_street",
    "contractor_city",
    "company_name",
    "name",
    "name_normalized",
    "first_name",
    "last_name",
    "contact_label",
    "firma",
)

_STRONG_TOKEN_MIN_LEN = 4
_NIP_WEIGHT = 5.0
_NAME_WEIGHT = 1.5
_LABEL_WEIGHT = 1.0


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


PARENT_ENTITY_KINDS = frozenset({"kunde", "lieferant", "subunternehmer", "mandant"})


def _entity_master_label(db: Session, entity_kind: str, entity_id: str) -> str:
    kind = str(entity_kind or "").strip()
    eid = str(entity_id or "").strip()
    if not kind or not eid:
        return eid or kind or "unknown"
    if kind == "kunde":
        row = db.get(Customer, eid)
        return str(getattr(row, "company_name", None) or eid)
    if kind == "mandant":
        row = db.get(Mandant, eid)
        return str(getattr(row, "company_name", None) or eid)
    if kind == "lieferant":
        row = db.get(Supplier, eid)
        return str(getattr(row, "name", None) or eid)
    if kind == "subunternehmer":
        row = db.get(Contractor, eid)
        return str(getattr(row, "company", None) or getattr(row, "name", None) or eid)
    return eid


def _probe_domain_suffixes(probe_emails: list[str]) -> set[str]:
    eb = _mail_utils()
    suffixes: set[str] = set()
    for raw_email in probe_emails:
        email = str(raw_email or "").strip().lower()
        if not email or "@" not in email:
            continue
        domain = eb.extract_email_domain(email)
        if not domain or eb.is_generic_email_domain(domain):
            continue
        suffixes.update(eb.email_domain_suffixes(domain))
    return suffixes


def _entity_email_matches_domain_suffix(
    eb: Any,
    *,
    domain_suffixes: set[str],
    registered_domain: str | None,
    entity_emails: list[str | None],
) -> bool:
    registered = str(registered_domain or "").strip().lower()
    if registered:
        for suffix in domain_suffixes:
            if eb.email_domains_match(suffix, registered):
                return True
    for raw in entity_emails:
        email = str(raw or "").strip().lower()
        if not email or "@" not in email:
            continue
        mail_domain = email.rsplit("@", 1)[-1]
        for suffix in domain_suffixes:
            if mail_domain == suffix or eb.email_domains_match(suffix, mail_domain):
                return True
    return False


def _master_domain_entity_hits(db: Session, domain_suffixes: set[str]) -> list[dict[str, Any]]:
    if not domain_suffixes:
        return []
    eb = _mail_utils()
    hits: list[dict[str, Any]] = []
    for row in db.scalars(select(Customer).where(Customer.deleted_at.is_(None))).all():
        if _entity_email_matches_domain_suffix(
            eb,
            domain_suffixes=domain_suffixes,
            registered_domain=str(getattr(row, "customer_domain", None) or ""),
            entity_emails=[str(getattr(row, "customer_email", None) or "")],
        ):
            hits.append(
                _candidate(
                    kind="kunde",
                    entity_id=str(row.id),
                    label=str(row.company_name or row.id),
                    score=0.78,
                    source="domain",
                    reason="identity_fallback_domain_kunde",
                )
            )
    for row in db.scalars(select(Mandant).where(Mandant.deleted_at.is_(None))).all():
        if _entity_email_matches_domain_suffix(
            eb,
            domain_suffixes=domain_suffixes,
            registered_domain=str(getattr(row, "email_domain", None) or ""),
            entity_emails=[],
        ):
            hits.append(
                _candidate(
                    kind="mandant",
                    entity_id=str(row.id),
                    label=str(row.company_name or row.id),
                    score=0.78,
                    source="domain",
                    reason="identity_fallback_domain_mandant",
                )
            )
    for row in db.scalars(select(Supplier).where(Supplier.deleted_at.is_(None))).all():
        if _entity_email_matches_domain_suffix(
            eb,
            domain_suffixes=domain_suffixes,
            registered_domain=str(getattr(row, "email_domain", None) or ""),
            entity_emails=[str(getattr(row, "email", None) or "")],
        ):
            hits.append(
                _candidate(
                    kind="lieferant",
                    entity_id=str(row.id),
                    label=str(row.name or row.id),
                    score=0.78,
                    source="domain",
                    reason="identity_fallback_domain_lieferant",
                )
            )
    for row in db.scalars(select(Contractor).where(Contractor.deleted_at.is_(None))).all():
        if _entity_email_matches_domain_suffix(
            eb,
            domain_suffixes=domain_suffixes,
            registered_domain=None,
            entity_emails=[
                str(getattr(row, "contractor_email", None) or ""),
                str(getattr(row, "contractor_email_alt_1", None) or ""),
                str(getattr(row, "contractor_email_alt_2", None) or ""),
            ],
        ):
            hits.append(
                _candidate(
                    kind="subunternehmer",
                    entity_id=str(row.id),
                    label=f"{row.contractor_name or ''} {row.contractor_first_name or ''}".strip() or str(row.id),
                    score=0.78,
                    source="domain",
                    reason="identity_fallback_domain_subunternehmer",
                )
            )
    owner_kind_map = {
        "kunde": "kunde",
        "lieferant": "lieferant",
        "mandant": "mandant",
        "subunternehmer": "subunternehmer",
    }
    for row in db.scalars(select(EntityEmail).where(EntityEmail.deleted_at.is_(None))).all():
        owner_kind = owner_kind_map.get(str(row.owner_kind or "").strip().lower())
        owner_id = str(row.owner_id or "").strip()
        if not owner_kind or not owner_id:
            continue
        if _entity_email_matches_domain_suffix(
            eb,
            domain_suffixes=domain_suffixes,
            registered_domain=None,
            entity_emails=[str(row.email or "")],
        ):
            hits.append(
                _candidate(
                    kind=owner_kind,
                    entity_id=owner_id,
                    label=_entity_master_label(db, owner_kind, owner_id),
                    score=0.79,
                    source="domain",
                    reason="identity_fallback_domain_entity_email",
                )
            )
    return hits


def _pattern_domain_entity_hits(db: Session, domain_suffixes: set[str]) -> list[dict[str, Any]]:
    eb = _mail_utils()
    from app.services.matchers.email_bool import load_entity_email_patterns, sender_matches_domain_pattern

    grouped = load_entity_email_patterns(db)
    hits: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for (entity_kind, entity_id), pattern_rows in grouped.items():
        kind = str(entity_kind or "").strip()
        eid = str(entity_id or "").strip()
        if not kind or not eid:
            continue
        matched = False
        reason = "identity_email_pattern_match"
        score = 0.85
        for row in pattern_rows:
            pat = str(row.get("pattern") or "").strip().lower()
            if not pat:
                continue
            for suffix in domain_suffixes:
                if sender_matches_domain_pattern(suffix, pat):
                    matched = True
                    reason = str(row.get("reason_code") or reason)
                    break
            if matched:
                break
        if not matched:
            continue
        key = (kind, eid)
        if key in seen:
            continue
        seen.add(key)
        hits.append(
            _candidate(
                kind=kind,
                entity_id=eid,
                label=_entity_master_label(db, kind, eid),
                score=score,
                source="pattern",
                reason=reason,
            )
        )
    return hits


def _contact_email_matches_suffix(email: str | None, suffix: str, *, eb: Any) -> bool:
    normalized = str(email or "").strip().lower()
    if not normalized or "@" not in normalized:
        return False
    mail_domain = normalized.rsplit("@", 1)[-1]
    return mail_domain == suffix or eb.email_domains_match(suffix, mail_domain)


def _contact_email_domain_hits(db: Session, domain_suffixes: set[str]) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    eb = _mail_utils()
    contact_specs: list[tuple[type, str, str, str, str]] = [
        (CustomerContact, "customer_id", "kunde", "kundenkontakt", "identity_fallback_contact_domain_kunde"),
        (SupplierContact, "supplier_id", "lieferant", "lieferantenkontakt", "identity_fallback_contact_domain_lieferant"),
        (ContractorContact, "contractor_id", "subunternehmer", "subunternehmerkontakt", "identity_fallback_contact_domain_subunternehmer"),
        (MandantContact, "mandant_id", "mandant", "mandantkontakt", "identity_fallback_contact_domain_mandant"),
    ]
    for suffix in domain_suffixes:
        suffix = str(suffix or "").strip().lower()
        if not suffix:
            continue
        like_pat = f"%@{suffix}"
        for model, fk_field, parent_kind, contact_kind, reason in contact_specs:
            rows = db.scalars(
                select(model).where(
                    model.deleted_at.is_(None),
                    model.email.is_not(None),
                    func.lower(model.email).like(like_pat),
                )
            ).all()
            alias_rows = db.scalars(select(model).where(model.deleted_at.is_(None))).all()
            seen_ids: set[str] = set()
            for row in rows:
                seen_ids.add(str(row.id))
            for row in alias_rows:
                if str(row.id) in seen_ids:
                    continue
                aliases = list(getattr(row, "email_aliases", None) or [])
                if not any(_contact_email_matches_suffix(alias, suffix, eb=eb) for alias in aliases):
                    continue
                rows = list(rows) + [row]
                seen_ids.add(str(row.id))
            for row in rows:
                parent_id = str(getattr(row, fk_field))
                hits.append(
                    _candidate(
                        kind=contact_kind,
                        entity_id=str(row.id),
                        label=f"{getattr(row, 'last_name', '')}, {getattr(row, 'first_name', '')}".strip(", "),
                        score=0.72,
                        source="contact_domain",
                        reason=reason,
                        parent_entity_kind=parent_kind,
                        parent_entity_id=parent_id,
                    )
                )
                hits.append(
                    _candidate(
                        kind=parent_kind,
                        entity_id=parent_id,
                        label=_entity_master_label(db, parent_kind, parent_id),
                        score=0.74,
                        source="contact_domain",
                        reason=reason,
                    )
                )
    return hits


def _dedupe_domain_hits(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for hit in hits:
        kind = str(hit.get("kind") or "")
        eid = str(hit.get("entity_id") or "")
        if kind in CONTACT_KINDS:
            pk = str(hit.get("parent_entity_kind") or "")
            pid = str(hit.get("parent_entity_id") or "")
            if not pk or not pid:
                continue
            key = (pk, pid)
        elif kind in PARENT_ENTITY_KINDS:
            key = (kind, eid)
        else:
            continue
        if key not in best or float(hit.get("score") or 0) > float(best[key].get("score") or 0):
            best[key] = dict(hit)
            if kind in CONTACT_KINDS:
                best[key]["kind"] = key[0]
                best[key]["entity_id"] = key[1]
    return sorted(best.values(), key=lambda item: -float(item.get("score") or 0))


def resolve_domain_identity_candidates(db: Session, *, probe_emails: list[str]) -> list[dict[str, Any]]:
    """Domain/pattern/contact-suffix lookup for all probe emails (sender, recipients, counterparty)."""
    suffixes = _probe_domain_suffixes(probe_emails)
    if not suffixes:
        return []
    hits: list[dict[str, Any]] = []
    hits.extend(_master_domain_entity_hits(db, suffixes))
    hits.extend(_pattern_domain_entity_hits(db, suffixes))
    hits.extend(_contact_email_domain_hits(db, suffixes))
    deduped = _dedupe_domain_hits(hits)
    for hit in deduped:
        kind = str(hit.get("kind") or "")
        eid = str(hit.get("entity_id") or "")
        if kind in PARENT_ENTITY_KINDS and eid:
            hit["label"] = _entity_master_label(db, kind, eid)
    return deduped


def domain_identity_apply_pick(candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return apply pick when exactly one parent entity matches."""
    parents: set[tuple[str, str]] = set()
    for candidate in candidates:
        kind = str(candidate.get("kind") or "")
        eid = str(candidate.get("entity_id") or "")
        if kind in PARENT_ENTITY_KINDS and eid:
            parents.add((kind, eid))
    if len(parents) != 1:
        return None
    kind, eid = next(iter(parents))
    return next(
        (c for c in candidates if str(c.get("kind") or "") == kind and str(c.get("entity_id") or "") == eid),
        {"kind": kind, "entity_id": eid, "score": 0.78, "reason": "identity_domain_match"},
    )


def _domain_entity_hits(db: Session, domain: str) -> list[dict[str, Any]]:
    eb = _mail_utils()
    if not domain or eb.is_generic_email_domain(domain):
        return []
    suffixes = set(eb.email_domain_suffixes(domain))
    hits: list[dict[str, Any]] = []
    hits.extend(_master_domain_entity_hits(db, suffixes))
    hits.extend(_pattern_domain_entity_hits(db, suffixes))
    hits.extend(_contact_email_domain_hits(db, suffixes))
    return _dedupe_domain_hits(hits)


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


def _binding_entity_kind(row: dict[str, Any]) -> str:
    kind = str(row.get("kind") or "")
    if kind in CONTACT_KINDS:
        return str(row.get("parent_entity_kind") or kind)
    return kind


def _binding_entity_id(row: dict[str, Any]) -> str:
    kind = str(row.get("kind") or "")
    if kind in CONTACT_KINDS:
        return str(row.get("parent_entity_id") or row.get("entity_id") or "").strip()
    return str(row.get("entity_id") or "").strip()


def _collect_binding_score_tokens(row: dict[str, Any]) -> list[tuple[str, float]]:
    tokens: list[tuple[str, float]] = []
    eb = _mail_utils()
    label = str(row.get("label") or "")
    for part in re.split(r"[\s,()]+", label):
        token = eb.normalize_token(part)
        if len(token) >= _STRONG_TOKEN_MIN_LEN:
            tokens.append((token, _LABEL_WEIGHT))

    basis = dict(row.get("identity_match_basis") or {})
    entity = dict(basis.get("entity") or {})
    contact = dict(basis.get("contact") or {})
    for source in (entity, contact):
        for field in _ENTITY_TOKEN_FIELDS:
            raw = str(source.get(field) or "").strip()
            if not raw:
                continue
            if field == "contractor_tax_id_pl_nip":
                digits = re.sub(r"\D+", "", raw)
                if len(digits) >= 8:
                    tokens.append((digits, _NIP_WEIGHT))
                    if len(digits) >= 10:
                        tokens.append((digits[-10:], _NIP_WEIGHT))
                continue
            parts = re.split(r"[\s,()/.-]+", raw) if field in {
                "contractor_name",
                "contractor_first_name",
                "company_name",
                "name",
                "name_normalized",
                "first_name",
                "last_name",
                "contact_label",
                "firma",
                "contractor_street",
                "contractor_city",
            } else [raw]
            for part in parts:
                token = eb.normalize_token(part)
                if len(token) < _STRONG_TOKEN_MIN_LEN:
                    continue
                weight = _NAME_WEIGHT if field in {
                    "contractor_name",
                    "contractor_first_name",
                    "company_name",
                    "name",
                    "name_normalized",
                    "first_name",
                    "last_name",
                } else _LABEL_WEIGHT
                tokens.append((token, weight))
    return tokens


def _score_binding_against_blob(row: dict[str, Any], *, normalized_blob: str, blob_digits: str) -> tuple[float, list[str]]:
    matched_tokens: list[str] = []
    score = 0.0
    nip_hit = False
    for token, weight in _collect_binding_score_tokens(row):
        if weight >= _NIP_WEIGHT and token in blob_digits:
            score += weight
            matched_tokens.append(f"nip:{token}")
            nip_hit = True
            continue
        if len(token) >= _STRONG_TOKEN_MIN_LEN and token in normalized_blob:
            score += weight
            matched_tokens.append(token)
    return score, matched_tokens


def _domain_context_boost(row: dict[str, Any], *, normalized_blob: str) -> tuple[float, list[str]]:
    entity_kind = _binding_entity_kind(row)
    matched: list[str] = []
    boost = 0.0
    if entity_kind == "lieferant" and any(token in normalized_blob for token in _LIEFERANT_CONTEXT_TOKENS):
        boost += 2.0
        matched.append("domain:lieferant_context")
    if entity_kind == "subunternehmer" and any(token in normalized_blob for token in _INVOICE_CONTEXT_TOKENS):
        boost += 1.5
        matched.append("domain:invoice_context")
    return boost, matched


def _disambiguation_apply_eligible(
    scored: list[tuple[float, dict[str, Any], list[str]]],
    *,
    sender_in_blob: bool = False,
) -> bool:
    if not scored:
        return False
    scored.sort(key=lambda item: (-item[0], str(item[1].get("label") or "").lower()))
    best_score, _, best_tokens = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else 0.0
    if any(token.startswith("nip:") for token in best_tokens):
        return True
    if sender_in_blob and best_score >= 1.0 and best_score > second_score:
        return True
    if best_score >= 3.0 and best_score - second_score >= 1.0:
        return True
    if best_score >= 2.0 and (len(scored) == 1 or best_score - second_score >= 1.0):
        return True
    return False


def disambiguate_shared_contact_bindings(
    db: Session,
    *,
    bindings: list[dict[str, Any]],
    probe_email: str | None = None,
    sender_email: str | None = None,
    sender_name: str | None = None,
    subject: str | None = None,
    body_preview: str | None = None,
    attachment_names: list[str] | None = None,
    attachment_texts: list[str] | None = None,
    classification_hint: str | None = None,
) -> DisambiguationResult:
    """Score shared-email bindings using label, entity master fields, and message/OCR text."""
    _ = db
    if not bindings or not detect_duplicate_email_bindings(bindings):
        return DisambiguationResult(reason="shared_contact_not_duplicate")

    target_kind = _CLASSIFICATION_ENTITY_KIND.get(str(classification_hint or "").strip())
    pool = [
        b
        for b in bindings
        if not target_kind
        or _binding_entity_kind(b) == target_kind
        or str(b.get("kind") or "") == target_kind
    ]
    if not pool:
        pool = list(bindings)

    eb = _mail_utils()
    effective_sender = str(sender_email or probe_email or "").strip() or None
    blob = eb.build_matching_token_blob(
        sender_email=effective_sender,
        sender_name=sender_name,
        subject=subject,
        body_preview=body_preview,
        signature_text=None,
        attachment_names=list(attachment_names or []),
        attachment_texts=list(attachment_texts or []),
    )
    normalized_blob = eb.normalize_token(blob)
    blob_digits = re.sub(r"\D+", "", normalized_blob)
    if not normalized_blob and not blob_digits:
        return DisambiguationResult(reason="shared_contact_empty_blob")

    sender_in_blob = bool(effective_sender and eb.normalize_token(effective_sender) in normalized_blob)

    scored_rows: list[tuple[float, dict[str, Any], list[str]]] = []
    for row in pool:
        score, matched_tokens = _score_binding_against_blob(
            row,
            normalized_blob=normalized_blob,
            blob_digits=blob_digits,
        )
        domain_boost, domain_tokens = _domain_context_boost(row, normalized_blob=normalized_blob)
        score += domain_boost
        matched_tokens = list(matched_tokens) + domain_tokens
        if score <= 0 and len(pool) > 1:
            continue
        scored_rows.append((score, row, matched_tokens))

    if not scored_rows:
        return DisambiguationResult(reason="shared_contact_no_token_hits")

    scored_rows.sort(key=lambda item: (-item[0], str(item[1].get("label") or "").lower()))
    best_score, winner, matched_tokens = scored_rows[0]
    apply_eligible = _disambiguation_apply_eligible(scored_rows, sender_in_blob=sender_in_blob)
    serialized = [
        {
            "score": round(float(score), 3),
            "label": str(row.get("label") or ""),
            "entity_kind": _binding_entity_kind(row),
            "entity_id": _binding_entity_id(row),
            "matched_tokens": tokens,
        }
        for score, row, tokens in scored_rows[:8]
    ]
    if not apply_eligible:
        return DisambiguationResult(
            winner=winner,
            confidence=round(float(best_score), 3),
            apply_eligible=False,
            scored=serialized,
            reason="shared_contact_ambiguous",
            matched_tokens=matched_tokens,
        )
    return DisambiguationResult(
        winner=winner,
        confidence=round(float(best_score), 3),
        apply_eligible=True,
        scored=serialized,
        reason="shared_contact_disambiguation_resolved",
        matched_tokens=matched_tokens,
    )


def fallback_duplicate_email(
    db: Session,
    *,
    probe_email: str,
    classification: str | None,
    subject: str | None,
    body_preview: str | None,
    attachment_names: list[str],
    attachment_texts: list[str] | None = None,
) -> IdentityFallbackResult | None:
    bindings = load_email_entity_bindings(db, email=probe_email)
    if not detect_duplicate_email_bindings(bindings):
        return None
    disambig = disambiguate_shared_contact_bindings(
        db,
        bindings=bindings,
        probe_email=probe_email,
        sender_email=probe_email,
        subject=subject,
        body_preview=body_preview,
        attachment_names=list(attachment_names or []),
        attachment_texts=list(attachment_texts or []),
        classification_hint=classification,
    )
    if not disambig.winner:
        return None
    best = disambig.winner
    entity_kind = _binding_entity_kind(best)
    entity_id = _binding_entity_id(best)
    return IdentityFallbackResult(
        candidates=[best],
        matchtype="duplicate_email",
        needs_review=not disambig.apply_eligible,
        contact_create_suggested=bool(str(best.get("kind") or "") in CONTACT_KINDS),
        commit_eligible=disambig.apply_eligible,
        reason=str(best.get("reason") or disambig.reason or "identity_fallback_duplicate_email"),
        suggested_entity_kind=entity_kind or "unknown",
        suggested_entity_id=entity_id or None,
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
                {
                    **_candidate(
                        kind=kind,
                        entity_id=entity_id,
                        label=label,
                        score=min(0.65, 0.42 + 0.08 * matched),
                        source="subject_pattern",
                        reason="identity_fallback_subject_pattern",
                    ),
                    "matched_tokens": matched,
                },
            )
        )
    if not scored:
        return None
    scored.sort(key=lambda item: (-item[0], -float(item[1].get("score") or 0.0), str(item[1].get("label") or "").lower()))
    best_count, best = scored[0]
    second_count = scored[1][0] if len(scored) > 1 else 0
    ambiguous = len(scored) > 1 and best_count == second_count
    auto_apply = best_count >= 2 and not ambiguous
    return IdentityFallbackResult(
        candidates=[best],
        matchtype="subject_pattern",
        needs_review=not auto_apply,
        commit_eligible=auto_apply,
        reason=str(best.get("reason") or "identity_fallback_subject_pattern"),
        suggested_entity_kind=str(best.get("kind") or "unknown"),
        suggested_entity_id=str(best.get("entity_id") or "") or None,
        suggested_entity_label=str(best.get("label") or "") or None,
    )


def _subject_has_invoice_signal(subject: str | None, attachment_names: list[str] | None) -> bool:
    blob = f"{subject or ''} {' '.join(attachment_names or [])}".lower()
    return any(token in blob for token in ("rechnung", "invoice", "faktura", "fv/", "korrektur", "gutschrift"))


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

    # E0 subject pattern (invoice mails from internal/accounting forward — before domain mandant)
    if classification in INVOICE_CLASSIFICATIONS and _subject_has_invoice_signal(subject, attachment_names):
        subj = fallback_subject_entity(
            db,
            subject=subject,
            attachment_names=list(attachment_names or []),
            classification=classification,
        )
        if subj and subj.candidates:
            return subj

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
        contact_label = " ".join(x for x in [first_name, last_name] if x).strip()
        if contact_hit:
            candidates = [contact_hit, best]
            matchtype = "domain_contact_suggested"
        else:
            candidates = [best]
            matchtype = "domain_suggested"
        return IdentityFallbackResult(
            candidates=candidates,
            matchtype=matchtype,
            needs_review=True,
            contact_create_suggested=False,
            enrichment_forms=[],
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
        attachment_texts=None,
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
