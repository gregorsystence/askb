"""Edge-case identity resolver for duplicate shared contact/master email bindings."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.contractor import Contractor
from app.models.contractor_contact import ContractorContact
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.models.mandant import Mandant
from app.models.mandant_contact import MandantContact
from app.models.supplier import Supplier
from app.models.supplier_contact import SupplierContact
from app.services.matchers.email_bool import build_matching_token_blob, normalize_token

SU_CLASSIFICATIONS = frozenset({"subcontractor_invoice", "subcontractor_timesheet"})
INVOICE_CLASSIFICATIONS = SU_CLASSIFICATIONS | {"supplier_invoice"}

DUPLICATE_CONTACT_RESOLVED = "identity_edge_duplicate_contact_resolved"
DUPLICATE_CONTACT_NEEDS_REVIEW = "identity_edge_duplicate_contact_needs_review"
SUBJECT_PATTERN_RESOLVED = "subject_pattern_prematch"
SUBJECT_PATTERN_NEEDS_REVIEW = "subject_pattern_ambiguous"

CLASSIFICATION_TARGET_KIND = {
    "subcontractor_invoice": "subunternehmer",
    "subcontractor_timesheet": "subunternehmer",
    "supplier_invoice": "lieferant",
}

POST_CLASSIFICATION_REASONS = frozenset(
    {
        SUBJECT_PATTERN_RESOLVED,
        SUBJECT_PATTERN_NEEDS_REVIEW,
        DUPLICATE_CONTACT_RESOLVED,
        DUPLICATE_CONTACT_NEEDS_REVIEW,
    }
)


@dataclass
class EmailEntityBinding:
    source: str
    contact_id: str | None
    entity_kind: str
    entity_id: str
    label: str
    keys: list[str] = field(default_factory=list)


@dataclass
class DuplicateEmailContext:
    sender_email: str
    bindings: list[EmailEntityBinding] = field(default_factory=list)
    contact_binding_count: int = 0
    distinct_entity_count: int = 0


@dataclass
class EdgeIdentityResolution:
    entity_kind: str
    entity_id: str
    label: str
    score: float
    reason: str
    needs_review: bool
    matched_tokens: int = 0
    edge_case: str = ""


def _contact_name_keys(first_name: str | None, last_name: str | None, *, extra: list[str | None] | None = None) -> list[str]:
    keys: list[str] = []
    for value in [first_name, last_name, *(extra or [])]:
        token = str(value or "").strip()
        if token:
            keys.append(token)
    return keys


def load_email_entity_bindings(db: Session, *, sender_email: str | None) -> list[EmailEntityBinding]:
    email = str(sender_email or "").strip().lower()
    if not email:
        return []

    bindings: list[EmailEntityBinding] = []

    contractor_contacts = db.execute(
        select(ContractorContact, Contractor)
        .join(Contractor, Contractor.id == ContractorContact.contractor_id)
        .where(
            ContractorContact.deleted_at.is_(None),
            Contractor.deleted_at.is_(None),
            func.lower(ContractorContact.email) == email,
        )
    ).all()
    for contact, parent in contractor_contacts:
        label = f"{parent.contractor_name or ''} {parent.contractor_first_name or ''}".strip() or parent.contractor_name or str(parent.id)
        bindings.append(
            EmailEntityBinding(
                source="subunternehmerkontakt",
                contact_id=str(contact.id),
                entity_kind="subunternehmer",
                entity_id=str(parent.id),
                label=label,
                keys=[
                    parent.contractor_name,
                    parent.contractor_first_name,
                    *_contact_name_keys(contact.first_name, contact.last_name, extra=[contact.position]),
                ],
            )
        )

    mandant_contacts = db.execute(
        select(MandantContact, Mandant)
        .join(Mandant, Mandant.id == MandantContact.mandant_id)
        .where(
            MandantContact.deleted_at.is_(None),
            Mandant.deleted_at.is_(None),
            func.lower(MandantContact.email) == email,
        )
    ).all()
    for contact, parent in mandant_contacts:
        bindings.append(
            EmailEntityBinding(
                source="mandantkontakt",
                contact_id=str(contact.id),
                entity_kind="mandant",
                entity_id=str(parent.id),
                label=str(parent.company_name or contact.last_name or parent.id),
                keys=[parent.company_name, *_contact_name_keys(contact.first_name, contact.last_name, extra=[contact.position])],
            )
        )

    supplier_contacts = db.execute(
        select(SupplierContact, Supplier)
        .join(Supplier, Supplier.id == SupplierContact.supplier_id)
        .where(
            SupplierContact.deleted_at.is_(None),
            Supplier.deleted_at.is_(None),
            func.lower(SupplierContact.email) == email,
        )
    ).all()
    for contact, parent in supplier_contacts:
        bindings.append(
            EmailEntityBinding(
                source="lieferantenkontakt",
                contact_id=str(contact.id),
                entity_kind="lieferant",
                entity_id=str(parent.id),
                label=str(parent.name or contact.last_name or parent.id),
                keys=[parent.name, parent.name_normalized, *_contact_name_keys(contact.first_name, contact.last_name, extra=[contact.position])],
            )
        )

    customer_contacts = db.execute(
        select(CustomerContact, Customer)
        .join(Customer, Customer.id == CustomerContact.customer_id)
        .where(
            CustomerContact.deleted_at.is_(None),
            Customer.deleted_at.is_(None),
            func.lower(CustomerContact.email) == email,
        )
    ).all()
    for contact, parent in customer_contacts:
        bindings.append(
            EmailEntityBinding(
                source="kundenkontakt",
                contact_id=str(contact.id),
                entity_kind="kunde",
                entity_id=str(parent.id),
                label=str(parent.company_name or contact.last_name or parent.id),
                keys=[parent.company_name, parent.company_name_normalized, *_contact_name_keys(contact.first_name, contact.last_name, extra=[contact.position])],
            )
        )

    contractors = db.execute(
        select(Contractor).where(
            Contractor.deleted_at.is_(None),
            or_(
                func.lower(Contractor.contractor_email) == email,
                func.lower(Contractor.contractor_email_alt_1) == email,
                func.lower(Contractor.contractor_email_alt_2) == email,
            ),
        )
    ).scalars().all()
    for row in contractors:
        bindings.append(
            EmailEntityBinding(
                source="subunternehmer_master",
                contact_id=None,
                entity_kind="subunternehmer",
                entity_id=str(row.id),
                label=f"{row.contractor_name or ''} {row.contractor_first_name or ''}".strip() or row.contractor_name or str(row.id),
                keys=[row.contractor_name, row.contractor_first_name, row.contractor_company],
            )
        )

    suppliers = db.execute(
        select(Supplier).where(
            Supplier.deleted_at.is_(None),
            func.lower(Supplier.email) == email,
        )
    ).scalars().all()
    for row in suppliers:
        bindings.append(
            EmailEntityBinding(
                source="lieferant_master",
                contact_id=None,
                entity_kind="lieferant",
                entity_id=str(row.id),
                label=str(row.name or row.id),
                keys=[row.name, row.name_normalized],
            )
        )

    return bindings


def detect_duplicate_email_context(db: Session, *, sender_email: str | None) -> DuplicateEmailContext | None:
    bindings = load_email_entity_bindings(db, sender_email=sender_email)
    if not bindings:
        return None

    contact_bindings = [row for row in bindings if row.contact_id]
    entity_keys = {(row.entity_kind, row.entity_id) for row in bindings}
    qualifies = len(contact_bindings) >= 2 or len(entity_keys) >= 2
    if not qualifies:
        return None

    return DuplicateEmailContext(
        sender_email=str(sender_email or "").strip().lower(),
        bindings=bindings,
        contact_binding_count=len(contact_bindings),
        distinct_entity_count=len(entity_keys),
    )


def _dedupe_bindings_by_entity(bindings: list[EmailEntityBinding]) -> list[EmailEntityBinding]:
    merged: dict[tuple[str, str], EmailEntityBinding] = {}
    for binding in bindings:
        key = (binding.entity_kind, binding.entity_id)
        existing = merged.get(key)
        if existing is None:
            merged[key] = binding
            continue
        keys = list(existing.keys)
        for value in binding.keys:
            if value and value not in keys:
                keys.append(value)
        existing.keys = keys
    return list(merged.values())


def _score_bindings_by_tokens(
    bindings: list[EmailEntityBinding],
    *,
    subject: str | None,
    body_preview: str | None,
    attachment_names: list[str],
    attachment_texts: list[str] | None = None,
) -> list[dict[str, Any]]:
    blob = build_matching_token_blob(
        sender_email=None,
        sender_name=None,
        subject=subject,
        body_preview=body_preview,
        signature_text=None,
        attachment_names=attachment_names,
        attachment_texts=attachment_texts,
    )
    normalized_blob = normalize_token(blob)
    if not normalized_blob:
        return []

    scored: list[dict[str, Any]] = []
    for binding in bindings:
        matched = 0
        for key in binding.keys:
            token = normalize_token(str(key or ""))
            if len(token) >= 4 and token in normalized_blob:
                matched += 1
        if matched <= 0:
            continue
        score = min(0.88, 0.42 + (0.08 * matched))
        scored.append(
            {
                "binding": binding,
                "score": score,
                "matched_tokens": matched,
            }
        )
    scored.sort(key=lambda row: (-float(row["score"]), str(row["binding"].label).lower()))
    return scored


def resolve_duplicate_email_identity(
    db: Session,
    *,
    context: DuplicateEmailContext,
    classification: str | None,
    subject: str | None,
    body_preview: str | None,
    attachment_names: list[str],
    attachment_texts: list[str] | None = None,
) -> EdgeIdentityResolution | None:
    target_kind = CLASSIFICATION_TARGET_KIND.get(str(classification or "").strip())
    if not target_kind:
        return None

    pool = _dedupe_bindings_by_entity([row for row in context.bindings if row.entity_kind == target_kind])
    if not pool:
        return None

    if len(pool) == 1:
        binding = pool[0]
        return EdgeIdentityResolution(
            entity_kind=binding.entity_kind,
            entity_id=binding.entity_id,
            label=binding.label,
            score=0.88,
            reason=DUPLICATE_CONTACT_RESOLVED,
            needs_review=False,
            matched_tokens=0,
            edge_case="duplicate_contact",
        )

    scored = _score_bindings_by_tokens(
        pool,
        subject=subject,
        body_preview=body_preview,
        attachment_names=attachment_names,
        attachment_texts=attachment_texts,
    )
    if not scored:
        return None

    best = scored[0]
    binding = best["binding"]
    ambiguous = len(scored) > 1 and abs(float(scored[0]["score"]) - float(scored[1]["score"])) < 0.06
    if ambiguous and scored[0]["binding"].entity_id != scored[1]["binding"].entity_id:
        return EdgeIdentityResolution(
            entity_kind=binding.entity_kind,
            entity_id=binding.entity_id,
            label=binding.label,
            score=float(best["score"]),
            reason=DUPLICATE_CONTACT_NEEDS_REVIEW,
            needs_review=True,
            matched_tokens=int(best["matched_tokens"]),
            edge_case="duplicate_contact",
        )

    needs_review = float(best["score"]) < 0.55
    return EdgeIdentityResolution(
        entity_kind=binding.entity_kind,
        entity_id=binding.entity_id,
        label=binding.label,
        score=float(best["score"]),
        reason=DUPLICATE_CONTACT_NEEDS_REVIEW if needs_review else DUPLICATE_CONTACT_RESOLVED,
        needs_review=needs_review,
        matched_tokens=int(best["matched_tokens"]),
        edge_case="duplicate_contact",
    )


def resolve_subject_pattern_edge(
    db: Session,
    *,
    subject: str | None,
    attachment_names: list[str],
    classification: str | None,
) -> EdgeIdentityResolution | None:
    from app.services.matchers.email_bool import resolve_subject_pattern_prematch

    if str(classification or "").strip() not in INVOICE_CLASSIFICATIONS | {"subcontractor_timesheet"}:
        return None

    prematch = resolve_subject_pattern_prematch(
        db,
        subject=subject,
        attachment_names=attachment_names,
        classification=str(classification or "").strip(),
    )
    if not prematch:
        return None

    return EdgeIdentityResolution(
        entity_kind=str(prematch.get("entity_kind") or "unknown"),
        entity_id=str(prematch.get("entity_id") or ""),
        label=str(prematch.get("label") or ""),
        score=float(prematch.get("score") or 0.0),
        reason=str(prematch.get("reason") or SUBJECT_PATTERN_RESOLVED),
        needs_review=bool(prematch.get("needs_review")),
        matched_tokens=0,
        edge_case="subject_pattern",
    )


def resolve_identity_edge_cases(
    db: Session,
    *,
    identity_state: str,
    sender_email: str | None,
    sender_name: str | None,
    subject: str | None,
    body_preview: str | None,
    signature_text: str | None,
    attachment_names: list[str],
    classification: str | None,
    attachment_texts: list[str] | None = None,
    recipient_hints: list[str] | None = None,
) -> EdgeIdentityResolution | None:
    """Resolve identity when primary from-mail matching is conflict/none due to duplicate contact bindings."""
    _ = (sender_name, signature_text, recipient_hints)
    state = str(identity_state or "").strip().lower()
    if state not in {"conflict", "none"}:
        return None

    classification_code = str(classification or "").strip()
    if not classification_code:
        return None

    duplicate_context = detect_duplicate_email_context(db, sender_email=sender_email)
    if duplicate_context:
        resolution = resolve_duplicate_email_identity(
            db,
            context=duplicate_context,
            classification=classification_code,
            subject=subject,
            body_preview=body_preview,
            attachment_names=attachment_names,
            attachment_texts=attachment_texts,
        )
        if resolution:
            return resolution

    return resolve_subject_pattern_edge(
        db,
        subject=subject,
        attachment_names=attachment_names,
        classification=classification_code,
    )


def apply_edge_identity_resolution(
    item: Any,
    resolution: EdgeIdentityResolution,
    *,
    duplicate_context: DuplicateEmailContext | None = None,
) -> None:
    edge_case = str(resolution.edge_case or "").strip()
    identity_source = {
        "duplicate_contact": "edge_duplicate_contact",
        "subject_pattern": "edge_subject_pattern",
    }.get(edge_case, "edge_identity_resolver")

    item.entity_kind = resolution.entity_kind
    item.prematch_entity_id = resolution.entity_id
    item.prematch_label = resolution.label
    item.prematch_confidence = resolution.score
    item.prematch_reason = resolution.reason
    item.matching_status = "needs_review" if resolution.needs_review else "matched"
    item.matching_score = resolution.score
    item.matching_quality = "green" if resolution.score >= 0.85 else "yellow" if resolution.score >= 0.55 else "red"

    reasons = dict(item.matching_reasons or {})
    reasons["identity_conflict"] = False
    reasons["identity_source"] = identity_source
    reasons["identity_edge_case"] = edge_case or None
    if edge_case == "duplicate_contact":
        reasons["identity_edge_duplicate_contact"] = True
        reasons["identity_edge_matched_tokens"] = resolution.matched_tokens
        if duplicate_context is not None:
            reasons["identity_edge_contact_bindings"] = duplicate_context.contact_binding_count
            reasons["identity_edge_distinct_entities"] = duplicate_context.distinct_entity_count
    elif edge_case == "subject_pattern":
        reasons["subject_pattern_prematch"] = True
    item.matching_reasons = reasons


# Backward-compatible aliases for existing smoke/import paths
detect_accounting_proxy_context = detect_duplicate_email_context
AccountingProxyContext = DuplicateEmailContext
ACCOUNTING_PROXY_RESOLVED = DUPLICATE_CONTACT_RESOLVED
ACCOUNTING_PROXY_NEEDS_REVIEW = DUPLICATE_CONTACT_NEEDS_REVIEW
