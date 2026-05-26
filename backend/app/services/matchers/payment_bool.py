"""Payment matching bool chain — 6-step pipeline (Abgleich / Entscheidung / Ziel)."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.banking_account import BankingAccount
from app.models.contractor import Contractor
from app.models.customer import Customer
from app.models.document_invoice import DocumentInvoice
from app.models.document_value_buzzword import DocumentValueBuzzword
from app.models.mandant import Mandant
from app.models.supplier import Supplier
from app.services.matchers.email_bool import entity_derived_contact_from_master
from app.services.iban_utils import enrich_iban_from_db, parse_iban_details
from app.services.payment_stage_matching_contract import ensure_abgleich_snapshot, write_entscheidung

_CONTACT_INHERIT_KINDS = frozenset({"subunternehmer"})

PAYMENTS_COMMIT_ENABLED = os.environ.get("PAYMENTS_COMMIT_ENABLED", "true").lower() not in ("0", "false", "no")

MATCH_THRESHOLD = 0.86
REVIEW_THRESHOLD = 0.7

INVOICE_REF_PATTERNS = (
    re.compile(r"(?:rechnung(?:s)?(?:nr|nummer)?|invoice|rg\.?)\s*[:#]?\s*([A-Za-z0-9][A-Za-z0-9\-/_]{2,32})", re.I),
    re.compile(r"\b(RE[-/]?\d{3,}[A-Za-z0-9\-/_]*)\b", re.I),
    re.compile(r"\b([A-Z]{2,4}[-/]?\d{4,}[A-Za-z0-9\-/_]*)\b"),
)

PAYMENT_ENTITY_BUZZWORD_PREFIX = "payment_entity_"


def normalize_iban(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = re.sub(r"\s+", "", str(value).upper())
    return cleaned or None


@dataclass
class PaymentContext:
    counterparty_name: str | None = None
    counterparty_iban: str | None = None
    counterparty_bic: str | None = None
    own_iban: str | None = None
    direction: str | None = None
    purpose: str | None = None
    bb_payload: dict | None = None
    mandant_id: UUID | None = None
    entity_kind_override: str | None = None
    entity_id_override: UUID | None = None
    bank_account_id_override: UUID | None = None
    invoice_id_override: UUID | None = None
    prematch_contact_id_override: UUID | None = None
    prematch_contact_label_override: str | None = None
    prematch_contact_manual_override: bool = False


@dataclass
class PaymentDecision:
    entity_kind: str | None = None
    entity_id: UUID | None = None
    entity_role: str | None = None
    bank_account_id: UUID | None = None
    own_iban: str | None = None
    own_bic: str | None = None
    own_account_holder: str | None = None
    suggested_bank_account: dict | None = None
    matching_status: str = "unmatched"
    matching_reasons: dict = field(default_factory=dict)
    field_signals: dict = field(default_factory=dict)
    blocking_reasons: list[str] = field(default_factory=list)
    commit_eligible: bool = False
    match_score: float | None = None
    match_candidates: list[dict] = field(default_factory=list)
    match_source: str | None = None
    invoice_id: UUID | None = None
    invoice_nr_extracted: str | None = None
    invoice_match_confidence: Decimal | None = None
    invoice_hint: dict | None = None
    abgleich: dict = field(default_factory=dict)
    entscheidung: dict = field(default_factory=dict)
    invoice_entity_conflict: bool = False


def _entity_label(db: Session, entity_kind: str | None, entity_id: UUID | None) -> str | None:
    if not entity_kind or not entity_id:
        return None
    if entity_kind == "kunde":
        row = db.get(Customer, entity_id)
        return row.company_name if row else None
    if entity_kind == "lieferant":
        row = db.get(Supplier, entity_id)
        return (row.company or row.name) if row else None
    if entity_kind == "subunternehmer":
        row = db.get(Contractor, entity_id)
        return (row.contractor_company or row.contractor_name) if row else None
    if entity_kind == "mandant":
        row = db.get(Mandant, entity_id)
        return row.company_name if row else None
    return None


def _resolve_payment_prematch_contact(
    db: Session,
    *,
    entity_kind: str | None,
    entity_id: UUID | None,
    counterparty_name: str | None = None,
    existing: dict | None = None,
    manual_override: bool = False,
    override_id: UUID | None = None,
    override_label: str | None = None,
) -> dict[str, Any]:
    if manual_override and override_id:
        return {
            "prematch_contact_id": str(override_id),
            "prematch_contact_label": override_label,
            "prematch_contact_inherited_from_entity": False,
            "manual_contact_override": True,
        }
    existing = dict(existing or {})
    if existing.get("manual_contact_override") and existing.get("prematch_contact_id"):
        return {
            "prematch_contact_id": str(existing["prematch_contact_id"]),
            "prematch_contact_label": existing.get("prematch_contact_label"),
            "prematch_contact_inherited_from_entity": bool(existing.get("prematch_contact_inherited_from_entity")),
            "manual_contact_override": True,
        }
    kind = str(entity_kind or "").strip()
    eid = str(entity_id or "") if entity_id else ""
    if not kind or not eid:
        return {}
    entity_label = _entity_label(db, kind, entity_id)
    derived = entity_derived_contact_from_master(db, entity_kind=kind, entity_id=eid)
    if derived:
        return {
            "prematch_contact_id": derived["contact_id"],
            "prematch_contact_label": derived["contact_label"],
            "prematch_contact_inherited_from_entity": kind in _CONTACT_INHERIT_KINDS,
            "manual_contact_override": False,
        }
    if kind in _CONTACT_INHERIT_KINDS:
        return {
            "prematch_contact_id": eid,
            "prematch_contact_label": entity_label or counterparty_name,
            "prematch_contact_inherited_from_entity": True,
            "manual_contact_override": False,
        }
    return {}


def build_payment_text_blob(ctx: PaymentContext, *, account_holder: str | None = None) -> str:
    parts = [
        str(ctx.counterparty_name or "").strip(),
        str(account_holder or "").strip(),
        str(ctx.purpose or "").strip(),
        str(ctx.counterparty_iban or "").strip(),
    ]
    return " \n ".join(p for p in parts if p)


@lru_cache(maxsize=1)
def _load_payment_buzzword_patterns(rows: tuple[tuple[str, str, int, bool], ...]) -> list[tuple[re.Pattern[str], int]]:
    compiled: list[tuple[re.Pattern[str], int]] = []
    for _field_key, pattern, priority, is_regex in rows:
        try:
            if is_regex:
                compiled.append((re.compile(pattern, re.IGNORECASE), priority))
            else:
                compiled.append((re.compile(re.escape(pattern), re.IGNORECASE), priority))
        except re.error:
            continue
    return compiled


def _load_payment_entity_buzzword_rows(db: Session) -> tuple[tuple[str, str, int, bool], ...]:
    rows = db.execute(
        select(
            DocumentValueBuzzword.field_key,
            DocumentValueBuzzword.pattern,
            DocumentValueBuzzword.priority,
            DocumentValueBuzzword.is_regex,
        )
        .where(
            DocumentValueBuzzword.deleted_at.is_(None),
            DocumentValueBuzzword.is_active.is_(True),
            DocumentValueBuzzword.field_key.like(f"{PAYMENT_ENTITY_BUZZWORD_PREFIX}%"),
        )
        .order_by(DocumentValueBuzzword.priority.desc())
    ).all()
    return tuple((str(r[0]), str(r[1]), int(r[2] or 0), bool(r[3])) for r in rows)


def _buzzword_weight(text_blob: str, db: Session) -> float:
    rows = _load_payment_entity_buzzword_rows(db)
    if not rows:
        return 0.0
    patterns = _load_payment_buzzword_patterns(rows)
    if not patterns:
        return 0.0
    total = 0
    matched = 0
    for pattern, priority in patterns:
        total += max(priority, 1)
        if pattern.search(text_blob):
            matched += max(priority, 1)
    if total <= 0:
        return 0.0
    return min(1.0, matched / total)


def _match_bank_by_iban(db: Session, iban: str | None) -> BankingAccount | None:
    norm = normalize_iban(iban)
    if not norm:
        return None
    rows = db.execute(select(BankingAccount).where(BankingAccount.deleted_at.is_(None))).scalars().all()
    for row in rows:
        if normalize_iban(row.iban) == norm:
            return row
    return None


def _entity_from_bank_account(bank: BankingAccount) -> tuple[str | None, UUID | None]:
    kind_map = {
        "kunde": "kunde",
        "customer": "kunde",
        "lieferant": "lieferant",
        "supplier": "lieferant",
        "subunternehmer": "subunternehmer",
        "contractor": "subunternehmer",
        "mandant": "mandant",
    }
    kind = kind_map.get(str(bank.owner_kind or "").lower())
    return kind, bank.owner_id


def _entity_label_variants(kind: str, row) -> list[str]:
    labels: list[str] = []
    if kind == "kunde":
        labels.append(str(row.company_name or ""))
    elif kind == "lieferant":
        company = str(row.company or "").strip()
        name = str(row.name or "").strip()
        first = str(row.first_name or "").strip()
        if company:
            labels.append(company)
        if name:
            labels.append(name)
        if first and name:
            labels.append(f"{first} {name}".strip())
    elif kind == "subunternehmer":
        company = str(row.contractor_company or "").strip()
        last = str(row.contractor_name or "").strip()
        first = str(row.contractor_first_name or "").strip()
        if company:
            labels.append(company)
        if last and first:
            labels.append(f"{first} {last}".strip())
        if last:
            labels.append(last)
    elif kind == "mandant":
        labels.append(str(row.company_name or ""))
    return [label for label in labels if len(label.strip()) >= 2]


def _score_label_in_text(label: str, text_blob: str, buzzword_boost: float) -> float:
    label_clean = label.strip()
    if len(label_clean) < 2:
        return 0.0
    text_l = text_blob.lower()
    label_l = label_clean.lower()
    if label_l in text_l:
        return min(0.98, 0.82 + buzzword_boost * 0.15)
    tokens = [t for t in re.split(r"[\s,.\-/]+", label_l) if len(t) >= 3]
    if not tokens:
        return 0.0
    hits = sum(1 for t in tokens if t in text_l)
    if hits == 0:
        return 0.0
    ratio = hits / len(tokens)
    return min(0.88, 0.55 + ratio * 0.25 + buzzword_boost * 0.1)


def _collect_buzzword_entity_candidates(
    db: Session,
    text_blob: str,
    *,
    mandant_id: UUID | None = None,
) -> list[dict]:
    if not text_blob or len(text_blob.strip()) < 3:
        return []
    buzzword_boost = _buzzword_weight(text_blob, db)
    found: list[dict] = []

    def _add(kind: str, eid: UUID, label: str, score: float, source: str = "buzzword_db") -> None:
        if score < REVIEW_THRESHOLD:
            return
        for existing in found:
            if existing["kind"] == kind and existing["id"] == str(eid):
                if score > existing["score"]:
                    existing.update({"label": label, "score": round(score, 3), "source": source})
                return
        found.append(
            {
                "kind": kind,
                "id": str(eid),
                "label": label,
                "score": round(score, 3),
                "source": source,
            }
        )

    for row in db.execute(select(Customer).where(Customer.deleted_at.is_(None))).scalars().all():
        for label in _entity_label_variants("kunde", row):
            _add("kunde", row.id, label, _score_label_in_text(label, text_blob, buzzword_boost))

    for row in db.execute(select(Supplier).where(Supplier.deleted_at.is_(None))).scalars().all():
        for label in _entity_label_variants("lieferant", row):
            _add("lieferant", row.id, label, _score_label_in_text(label, text_blob, buzzword_boost))

    for row in db.execute(select(Contractor).where(Contractor.deleted_at.is_(None))).scalars().all():
        for label in _entity_label_variants("subunternehmer", row):
            _add("subunternehmer", row.id, label, _score_label_in_text(label, text_blob, buzzword_boost))

    mandant_stmt = select(Mandant).where(Mandant.deleted_at.is_(None))
    if mandant_id:
        mandant_stmt = mandant_stmt.where(Mandant.id == mandant_id)
    for row in db.execute(mandant_stmt).scalars().all():
        for label in _entity_label_variants("mandant", row):
            _add("mandant", row.id, label, _score_label_in_text(label, text_blob, buzzword_boost))

    found.sort(key=lambda c: float(c.get("score") or 0), reverse=True)
    return found


def _extract_invoice_refs(purpose: str | None) -> list[str]:
    if not purpose:
        return []
    refs: list[str] = []
    for pattern in INVOICE_REF_PATTERNS:
        for match in pattern.finditer(purpose):
            ref = str(match.group(1) or "").strip()
            if len(ref) >= 3 and ref not in refs:
                refs.append(ref)
    return refs


def _invoice_entity_from_row(row: DocumentInvoice) -> tuple[str | None, UUID | None, str]:
    sender_type = str(row.sender_type or "").lower()
    sender_id = row.sender_reference_id
    if not sender_id:
        return None, None, ""
    kind_map = {
        "contractor": "subunternehmer",
        "subunternehmer": "subunternehmer",
        "supplier": "lieferant",
        "lieferant": "lieferant",
        "customer": "kunde",
        "kunde": "kunde",
        "mandant": "mandant",
    }
    kind = kind_map.get(sender_type)
    try:
        eid = UUID(str(sender_id))
    except ValueError:
        return None, None, ""
    label = row.sender_name or row.invoice_nr or ""
    return kind, eid, label


def _match_invoice_by_purpose(db: Session, purpose: str | None, *, mandant_id: UUID | None = None) -> list[dict]:
    refs = _extract_invoice_refs(purpose)
    if not refs:
        return []
    candidates: list[dict] = []
    for ref in refs[:5]:
        stmt = select(DocumentInvoice).where(
            DocumentInvoice.deleted_at.is_(None),
            or_(
                DocumentInvoice.invoice_nr.ilike(ref),
                DocumentInvoice.invoice_nr.ilike(f"%{ref}%"),
            ),
        )
        if mandant_id:
            stmt = stmt.where(DocumentInvoice.mandant_id == mandant_id)
        rows = db.execute(stmt.limit(5)).scalars().all()
        for row in rows:
            kind, eid, label = _invoice_entity_from_row(row)
            if not kind or not eid:
                continue
            candidates.append(
                {
                    "kind": kind,
                    "id": str(eid),
                    "label": label or row.invoice_nr or ref,
                    "score": 0.92,
                    "source": "invoice_reference",
                    "invoice_id": str(row.id),
                    "invoice_nr": row.invoice_nr,
                    "reference": ref,
                }
            )
    deduped: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for cand in candidates:
        key = (cand["kind"], cand["id"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(cand)
    return deduped


def _resolve_own_iban(ctx: PaymentContext) -> str | None:
    if ctx.own_iban:
        return ctx.own_iban
    if ctx.bb_payload:
        return ctx.bb_payload.get("account") or ctx.bb_payload.get("own_iban") or ctx.bb_payload.get("iban")
    return None


def run_payment_abgleich(ctx: PaymentContext, db: Session) -> dict:
    """Step 3: collect frozen bestand candidates."""
    text_blob = build_payment_text_blob(ctx)
    counterparty_iban = normalize_iban(ctx.counterparty_iban)
    bank_candidates: list[dict] = []
    entity_candidates: list[dict] = []

    counterparty_bank = _match_bank_by_iban(db, counterparty_iban) if counterparty_iban else None
    if counterparty_bank:
        iban_kind, iban_eid = _entity_from_bank_account(counterparty_bank)
        if iban_kind and iban_eid:
            label = counterparty_bank.account_holder_name or ctx.counterparty_name or iban_kind
            bank_candidates.append(
                {
                    "kind": iban_kind,
                    "id": str(iban_eid),
                    "label": label,
                    "score": 1.0,
                    "source": "counterparty_iban",
                    "bank_account_id": str(counterparty_bank.id),
                }
            )
            entity_candidates.append(dict(bank_candidates[-1]))

    holder = counterparty_bank.account_holder_name if counterparty_bank else None
    if holder:
        text_blob = build_payment_text_blob(ctx, account_holder=holder)

    for cand in _collect_buzzword_entity_candidates(db, text_blob, mandant_id=ctx.mandant_id):
        entity_candidates.append(cand)

    invoice_candidates = _match_invoice_by_purpose(db, ctx.purpose, mandant_id=ctx.mandant_id)

    entity_candidates.sort(key=lambda c: float(c.get("score") or 0), reverse=True)
    seen_entity: set[tuple[str, str]] = set()
    deduped_entity: list[dict] = []
    for cand in entity_candidates:
        key = (cand["kind"], cand["id"])
        if key in seen_entity:
            continue
        seen_entity.add(key)
        deduped_entity.append(cand)

    return {
        "text_blob": text_blob,
        "bank_candidates": bank_candidates[:12],
        "entity_candidates": deduped_entity[:12],
        "invoice_candidates": invoice_candidates[:12],
        "account_holder_name": holder,
    }


def _apply_candidate_status(decision: PaymentDecision, candidates: list[dict], *, manual: bool) -> None:
    strong = [c for c in candidates if float(c.get("score") or 0) >= MATCH_THRESHOLD]
    review = [c for c in candidates if REVIEW_THRESHOLD <= float(c.get("score") or 0) < MATCH_THRESHOLD]

    if manual and decision.entity_id:
        decision.matching_status = "matched"
        decision.match_score = 1.0
        decision.match_source = "manual"
        return

    if len(strong) >= 2:
        decision.matching_status = "needs_review"
        decision.match_score = float(strong[0]["score"])
        decision.match_source = strong[0].get("source")
        if "multiple_entity_candidates" not in decision.blocking_reasons:
            decision.blocking_reasons.append("multiple_entity_candidates")
        if "entity_needs_review" not in decision.blocking_reasons:
            decision.blocking_reasons.append("entity_needs_review")
        return

    if len(strong) == 1:
        cand = strong[0]
        decision.entity_kind = cand.get("kind")
        try:
            decision.entity_id = UUID(str(cand.get("id")))
        except (ValueError, TypeError):
            decision.entity_id = None
        decision.matching_status = "matched"
        decision.match_score = float(cand["score"])
        decision.match_source = cand.get("source")
        if cand.get("bank_account_id"):
            try:
                decision.bank_account_id = UUID(str(cand["bank_account_id"]))
            except (ValueError, TypeError):
                pass
        if cand.get("invoice_id"):
            try:
                decision.invoice_id = UUID(str(cand["invoice_id"]))
            except (ValueError, TypeError):
                pass
            decision.invoice_nr_extracted = cand.get("invoice_nr") or cand.get("reference")
            decision.invoice_match_confidence = Decimal("0.92")
        return

    if review:
        decision.matching_status = "needs_review"
        decision.match_score = float(review[0]["score"])
        decision.match_source = review[0].get("source")
        if "entity_needs_review" not in decision.blocking_reasons:
            decision.blocking_reasons.append("entity_needs_review")
        return

    decision.matching_status = "unmatched"
    decision.match_score = float(candidates[0]["score"]) if candidates else None
    decision.match_source = None
    if "entity_missing" not in decision.blocking_reasons:
        decision.blocking_reasons.append("entity_missing")


def validate_payment_decision(decision: PaymentDecision, abgleich: dict) -> None:
    """Step 5: invoice vs entity cross-check."""
    invoice_candidates = abgleich.get("invoice_candidates") or []
    if not invoice_candidates:
        decision.field_signals["invoice"] = "none"
        return

    top_invoice = invoice_candidates[0]
    inv_kind = top_invoice.get("kind")
    inv_id = top_invoice.get("id")
    if top_invoice.get("invoice_id") and not decision.invoice_id:
        try:
            decision.invoice_id = UUID(str(top_invoice["invoice_id"]))
        except (ValueError, TypeError):
            pass
        decision.invoice_nr_extracted = top_invoice.get("invoice_nr") or top_invoice.get("reference")
        decision.invoice_match_confidence = Decimal("0.92")
        decision.invoice_hint = {
            "invoice_id": top_invoice.get("invoice_id"),
            "invoice_nr": top_invoice.get("invoice_nr"),
            "reference": top_invoice.get("reference"),
        }

    if decision.entity_id and inv_kind and inv_id:
        if str(decision.entity_kind) != str(inv_kind) or str(decision.entity_id) != str(inv_id):
            decision.invoice_entity_conflict = True
            decision.matching_status = "needs_review"
            if "invoice_entity_conflict" not in decision.blocking_reasons:
                decision.blocking_reasons.append("invoice_entity_conflict")
            decision.field_signals["invoice"] = "conflict"
            return

    decision.field_signals["invoice"] = "matched" if decision.invoice_id else "hint"


def evaluate_payment(ctx: PaymentContext, db: Session) -> PaymentDecision:
    """Steps 2–6 orchestrator."""
    decision = PaymentDecision()
    signals: dict = {}
    blocking: list[str] = []

    own_iban = _resolve_own_iban(ctx)
    own_bank = _match_bank_by_iban(db, own_iban)
    if own_bank:
        decision.own_iban = own_bank.iban
        decision.own_bic = own_bank.bic
        decision.own_account_holder = own_bank.account_holder_name
        signals["own_bank"] = "linked"
    elif own_iban:
        decision.own_iban = own_iban
        signals["own_bank"] = "unknown_in_db"
    else:
        signals["own_bank"] = "none"

    manual_kind = bool(
        ctx.entity_kind_override
        and str(ctx.entity_kind_override).strip() not in {"", "unknown"}
    )
    manual = bool(manual_kind and ctx.entity_id_override)
    abgleich = run_payment_abgleich(ctx, db)
    decision.abgleich = abgleich

    candidates: list[dict] = list(abgleich.get("entity_candidates") or [])
    for inv in abgleich.get("invoice_candidates") or []:
        if not any(c.get("kind") == inv.get("kind") and c.get("id") == inv.get("id") for c in candidates):
            candidates.append(inv)
    candidates.sort(key=lambda c: float(c.get("score") or 0), reverse=True)

    counterparty_iban = normalize_iban(ctx.counterparty_iban)
    counterparty_bank = _match_bank_by_iban(db, counterparty_iban) if counterparty_iban else None

    if manual:
        decision.entity_kind = ctx.entity_kind_override
        decision.entity_id = ctx.entity_id_override
        decision.match_score = 1.0
        decision.match_source = "manual"
        decision.matching_status = "matched"
        signals["entity_match"] = {"kind": ctx.entity_kind_override, "source": "manual", "score": 1.0}
    elif manual_kind:
        decision.entity_kind = ctx.entity_kind_override
        decision.entity_id = None
        decision.match_score = 0.5
        decision.match_source = "manual"
        decision.matching_status = "needs_review"
        signals["entity_match"] = {"kind": ctx.entity_kind_override, "source": "manual_kind", "score": 0.5}
    elif counterparty_bank and abgleich.get("bank_candidates"):
        top = abgleich["bank_candidates"][0]
        decision.entity_kind = top.get("kind")
        try:
            decision.entity_id = UUID(str(top.get("id")))
        except (ValueError, TypeError):
            decision.entity_id = None
        if top.get("bank_account_id"):
            try:
                decision.bank_account_id = UUID(str(top["bank_account_id"]))
            except (ValueError, TypeError):
                pass
        decision.matching_status = "matched"
        decision.match_score = 1.0
        decision.match_source = "counterparty_iban"
        signals["entity_match"] = {"kind": top.get("kind"), "source": "counterparty_iban", "score": 1.0}
        signals["counterparty_bank"] = "linked"
    else:
        signals["counterparty_bank"] = "missing" if counterparty_iban else "no_iban"
        if not decision.entity_id:
            _apply_candidate_status(decision, candidates, manual=False)

    if ctx.invoice_id_override:
        decision.invoice_id = ctx.invoice_id_override

    validate_payment_decision(decision, abgleich)

    if ctx.direction in {"inbound", "outbound"}:
        decision.entity_role = "sender" if ctx.direction == "inbound" else "recipient"
    else:
        blocking.append("direction_missing")

    linked_bank_id = ctx.bank_account_id_override
    if linked_bank_id:
        decision.bank_account_id = linked_bank_id
        signals["counterparty_bank"] = "linked_manual"
    elif decision.entity_id and counterparty_iban and not counterparty_bank and not decision.bank_account_id:
        parsed = parse_iban_details(counterparty_iban)
        bank_prefill = enrich_iban_from_db(db, parsed)
        if not bank_prefill.get("bankname") and ctx.counterparty_bic:
            from app.services.bank_lookup import lookup_bic_metadata
            bic_meta = lookup_bic_metadata(db, ctx.counterparty_bic)
            bank_prefill["bankname"] = bank_prefill.get("bankname") or bic_meta.get("bankname")
            bank_prefill["blz"] = bank_prefill.get("blz") or bic_meta.get("blz")
            bank_prefill["bic"] = bank_prefill.get("bic") or bic_meta.get("bic") or ctx.counterparty_bic
        decision.suggested_bank_account = {
            "iban": bank_prefill.get("iban") or counterparty_iban,
            "bic": bank_prefill.get("bic") or ctx.counterparty_bic,
            "blz": bank_prefill.get("blz"),
            "bankname": bank_prefill.get("bankname"),
            "account_holder_name": bank_prefill.get("account_holder_name_hint") or ctx.counterparty_name,
            "owner_kind": decision.entity_kind,
            "owner_id": str(decision.entity_id),
            "existing_account_id": bank_prefill.get("existing_account_id"),
        }
        signals["suggested_bank_account"] = "counterparty_iban_new"
        blocking.append("bank_account_missing")
    elif counterparty_iban and not counterparty_bank and not decision.entity_id:
        blocking.append("bank_account_unlinked")

    decision.match_candidates = candidates[:12]
    decision.field_signals = {**signals, **decision.field_signals}
    decision.blocking_reasons = list(dict.fromkeys(blocking + decision.blocking_reasons))

    invoice_status = decision.field_signals.get("invoice", "none")
    bank_status = "linked" if decision.bank_account_id else ("suggested" if decision.suggested_bank_account else "missing")
    entity_status = decision.matching_status
    decision.field_signals["ampel"] = {
        "entity": entity_status,
        "bank": bank_status,
        "invoice": invoice_status,
        "commit": "ready" if decision.matching_status == "matched" and decision.bank_account_id else "blocked",
    }

    decision.commit_eligible = (
        decision.matching_status == "matched"
        and decision.bank_account_id is not None
        and "direction_missing" not in decision.blocking_reasons
        and not decision.invoice_entity_conflict
    )
    if decision.matching_status == "matched" and not decision.bank_account_id:
        if "bank_account_missing" not in decision.blocking_reasons:
            decision.blocking_reasons.append("bank_account_missing")

    existing_entscheidung: dict[str, Any] = {}
    contact_patch = _resolve_payment_prematch_contact(
        db,
        entity_kind=decision.entity_kind,
        entity_id=decision.entity_id,
        counterparty_name=ctx.counterparty_name,
        existing=existing_entscheidung,
        manual_override=ctx.prematch_contact_manual_override,
        override_id=ctx.prematch_contact_id_override,
        override_label=ctx.prematch_contact_label_override,
    )
    if not contact_patch.get("prematch_contact_id") and decision.entity_kind in {"kunde", "lieferant", "mandant"}:
        if "prematch_contact_missing" not in decision.blocking_reasons:
            decision.blocking_reasons.append("prematch_contact_missing")

    decision.entscheidung = {
        "entity_kind": decision.entity_kind,
        "entity_id": str(decision.entity_id) if decision.entity_id else None,
        "entity_label": _entity_label(db, decision.entity_kind, decision.entity_id),
        "bank_account_id": str(decision.bank_account_id) if decision.bank_account_id else None,
        "invoice_id": str(decision.invoice_id) if decision.invoice_id else None,
        "invoice_nr_extracted": decision.invoice_nr_extracted,
        "invoice_match_confidence": float(decision.invoice_match_confidence) if decision.invoice_match_confidence else None,
        "match_source": decision.match_source,
        "match_score": decision.match_score,
        "matching_status": decision.matching_status,
        "commit_eligible": decision.commit_eligible,
        "match_candidates": decision.match_candidates,
        "suggested_bank_account": decision.suggested_bank_account,
        "field_signals": decision.field_signals,
        "blocking_reasons": decision.blocking_reasons,
        "invoice_entity_conflict": decision.invoice_entity_conflict,
        "manual_override": manual,
        **contact_patch,
    }

    decision.matching_reasons = {
        "abgleich": abgleich,
        "entscheidung": decision.entscheidung,
    }

    return decision


def apply_decision_to_stage_item_contract(item, decision: PaymentDecision) -> None:
    """Persist decision + frozen abgleich on stage item."""
    abgleich = decision.abgleich or {}
    ensure_abgleich_snapshot(
        item,
        text_blob=str(abgleich.get("text_blob") or ""),
        bb_external_id=item.bb_external_id,
        counterparty_name=item.counterparty_name,
        counterparty_iban=item.counterparty_iban,
        purpose=item.purpose,
        account_holder_name=abgleich.get("account_holder_name"),
        bank_candidates=abgleich.get("bank_candidates"),
        entity_candidates=abgleich.get("entity_candidates"),
        invoice_candidates=abgleich.get("invoice_candidates"),
        force=True,
    )
    write_entscheidung(item, decision.entscheidung or {})
