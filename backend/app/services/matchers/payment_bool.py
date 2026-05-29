"""Payment matching bool chain — 6-step pipeline (Abgleich / Entscheidung / Ziel)."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.banking_account import BankingAccount
from app.models.contractor import Contractor
from app.models.contractor_contact import ContractorContact
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.models.mandant_contact import MandantContact
from app.models.supplier_contact import SupplierContact
from app.models.document_invoice import DocumentInvoice
from app.models.document_value_buzzword import DocumentValueBuzzword
from app.models.finanzen import Finanzamt
from app.models.mandant import Mandant
from app.models.other_contact import OtherContact
from app.models.supplier import Supplier
from app.services.matchers.email_bool import entity_derived_contact_from_master
from app.services.payment_bank_state import resolve_payment_bank_state
from app.services.payment_posting_match import (
    extract_bb_posting_account,
    infer_entity_kind_from_posting_account,
    resolve_posting_account_suggestion,
)
from app.services.iban_utils import enrich_iban_from_db, parse_iban_details
from app.services.payment_atm_detect import atm_detection_context_from_payment_context, is_atm_cash_withdrawal
from app.services.payment_stage_matching_contract import (
    ensure_abgleich_snapshot,
    payment_commit_eligible_from_fields,
    write_entscheidung,
)

_CONTACT_INHERIT_KINDS = frozenset({"subunternehmer"})
_EXTERNAL_ENTITY_KINDS = frozenset({"subunternehmer", "lieferant", "kunde"})
_PREFILL_REVIEW_SOURCES = frozenset(
    {
        "counterparty_iban",
        "invoice_by_purpose",
        "invoice_reference",
        "bank_entity_confirmed",
        "bank_entity_authoritative",
        "posting_bank_crosscheck",
    }
)

PAYMENTS_COMMIT_ENABLED = os.environ.get("PAYMENTS_COMMIT_ENABLED", "true").lower() not in ("0", "false", "no")

MATCH_THRESHOLD = 0.86
REVIEW_THRESHOLD = 0.7

INVOICE_REF_PATTERNS = (
    re.compile(r"(?:rechnung(?:s)?(?:nr|nummer)?|invoice|rg\.?)\s*[:#]?\s*([A-Za-z0-9][A-Za-z0-9\-/_]{2,32})", re.I),
    re.compile(r"rg[-\s]?nr\s*([0-9][0-9/\-]{2,24})", re.I),
    re.compile(r"\b(RE[-/]?\d{3,}[A-Za-z0-9\-/_]*)\b", re.I),
    re.compile(r"\b([A-Z]{2,4}[-/]?\d{4,}[A-Za-z0-9\-/_]*)\b"),
)
_ASKB_OUTGOING_INVOICE_REF = re.compile(r"^\d{1,3}-\d{2}-\d{2}$")

PAYMENT_ENTITY_BUZZWORD_PREFIX = "payment_entity_"

_PRIVATENTNAHME_PATTERN = re.compile(r"privatentnahme", re.I)
_PRIVATEINLAGE_PATTERN = re.compile(r"privateinlage", re.I)
_KAI_BISCHOFF_PATTERN = re.compile(r"kai\s+bischoff", re.I)
_N26_CREDIT_REPAYMENT_PATTERN = re.compile(
    r"consumer\s+credit\s+repayment|rückzahlung\s+des\s+n26\s+kredit|kreditrückzahlung|kreditrate",
    re.I,
)
_N26_CREDIT_COUNTERPARTY_PATTERN = re.compile(r"n26\s+(bank|kredit)", re.I)
_N26_BANK_FEE_PATTERN = re.compile(
    r"n26\s+metal\s+mitgliedschaft|metal\s+mitgliedschaft|dispokredit.*n26|zul[aä]ssiger\s+dispokredit",
    re.I,
)
_MICROSOFT_COUNTERPARTY_PATTERN = re.compile(r"msft\s*\*|microsoft(\s|$)", re.I)
_MICROSOFT_PURPOSE_PATTERN = re.compile(r"office\s*365|o365|microsoft\s*365", re.I)
_MOPLA_PATTERN = re.compile(r"mo\.?pla|mopla\s+bewegt|d-ticket|deutschland\s*ticket", re.I)
_MANDANT_NAME_HINTS = ("askb anlagenservice", "askb deutschland")
_AUTHORITATIVE_ENTITY_SOURCES = frozenset(
    {
        "counterparty_iban",
        "manual",
        "bank_entity_confirmed",
        "bank_entity_authoritative",
        "posting_bank_crosscheck",
        "rule_microsoft_o365",
        "rule_mopla_dticket",
        "rule_n26_bank_fee_lieferant",
    }
)
_CANDIDATE_TIE_BREAK_GAP = 0.08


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
    queue_id: UUID | None = None
    entity_kind_override: str | None = None
    entity_id_override: UUID | None = None
    bank_account_id_override: UUID | None = None
    invoice_id_override: UUID | None = None
    prematch_contact_id_override: UUID | None = None
    prematch_contact_label_override: str | None = None
    prematch_contact_manual_override: bool = False
    existing_entscheidung: dict | None = None
    bb_posting_account_override: str | None = None
    bb_posting_account_manual_override: bool = False
    account_holder_name: str | None = None


@dataclass
class PaymentDecision:
    entity_kind: str | None = None
    entity_id: UUID | None = None
    entity_role: str | None = None
    bank_account_id: UUID | None = None
    own_iban: str | None = None
    own_bic: str | None = None
    own_account_holder: str | None = None
    own_bank_account_id: UUID | None = None
    mandant_id: UUID | None = None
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
    bb_posting_account: str | None = None
    bb_posting_account_source: str | None = None
    bb_posting_account_confidence: float | None = None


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
    if entity_kind == "other_contact":
        row = db.get(OtherContact, entity_id)
        if not row:
            return None
        return row.contact_label or row.firma or row.email
    if entity_kind == "finanzamt":
        row = db.get(Finanzamt, entity_id)
        return (row.name or row.company) if row else None
    return None


def _validate_prematch_contact_scope(
    db: Session,
    entity_kind: str | None,
    entity_id: UUID | None,
    contact_id: UUID | None,
) -> bool:
    kind = str(entity_kind or "").strip()
    if not kind or not entity_id or not contact_id:
        return False
    if kind == "other_contact":
        return contact_id == entity_id
    if kind == "subunternehmer":
        row = db.get(ContractorContact, contact_id)
        return (
            row is not None
            and row.deleted_at is None
            and row.contractor_id == entity_id
        )
    if kind == "mandant":
        row = db.get(MandantContact, contact_id)
        return (
            row is not None
            and row.deleted_at is None
            and row.mandant_id == entity_id
        )
    if kind == "lieferant":
        row = db.get(SupplierContact, contact_id)
        return (
            row is not None
            and row.deleted_at is None
            and row.supplier_id == entity_id
        )
    if kind == "kunde":
        row = db.get(CustomerContact, contact_id)
        return (
            row is not None
            and row.deleted_at is None
            and row.customer_id == entity_id
        )
    return False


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
        if _validate_prematch_contact_scope(db, entity_kind, entity_id, override_id):
            return {
                "prematch_contact_id": str(override_id),
                "prematch_contact_label": override_label,
                "prematch_contact_inherited_from_entity": False,
                "manual_contact_override": True,
            }
        return {}
    existing = dict(existing or {})
    if existing.get("manual_contact_override") and existing.get("prematch_contact_id"):
        try:
            existing_contact_id = UUID(str(existing["prematch_contact_id"]))
        except (ValueError, TypeError):
            existing_contact_id = None
        if existing_contact_id and _validate_prematch_contact_scope(
            db, entity_kind, entity_id, existing_contact_id
        ):
            return {
                "prematch_contact_id": str(existing["prematch_contact_id"]),
                "prematch_contact_label": existing.get("prematch_contact_label"),
                "prematch_contact_inherited_from_entity": bool(existing.get("prematch_contact_inherited_from_entity")),
                "manual_contact_override": True,
            }
    if existing.get("prematch_contact_id") and not existing.get("manual_contact_override"):
        try:
            stale_contact_id = UUID(str(existing["prematch_contact_id"]))
        except (ValueError, TypeError):
            stale_contact_id = None
        if stale_contact_id and _validate_prematch_contact_scope(
            db, entity_kind, entity_id, stale_contact_id
        ):
            return {
                "prematch_contact_id": str(existing["prematch_contact_id"]),
                "prematch_contact_label": existing.get("prematch_contact_label"),
                "prematch_contact_inherited_from_entity": bool(existing.get("prematch_contact_inherited_from_entity")),
                "manual_contact_override": False,
            }
    kind = str(entity_kind or "").strip()
    eid = str(entity_id or "") if entity_id else ""
    if not kind or not eid:
        return {}
    entity_label = _entity_label(db, kind, entity_id)
    if kind == "mandant":
        return {}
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
    if kind == "other_contact":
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


def _normalize_counterparty_name(name: str | None) -> str:
    """Strip SEPA address tails (N26: company + padded street/PLZ in one field)."""
    raw = str(name or "").strip()
    if not raw:
        return raw
    if re.search(r"\s{3,}", raw):
        head = re.split(r"\s{3,}", raw, maxsplit=1)[0].strip()
        if len(head) >= 4:
            return head
    return raw


def _counterparty_text_blob(ctx: PaymentContext, *, account_holder: str | None = None) -> str:
    parts = [
        _normalize_counterparty_name(ctx.counterparty_name),
        str(account_holder or "").strip(),
    ]
    return " \n ".join(p for p in parts if p)


def _purpose_text_blob(ctx: PaymentContext) -> str:
    return str(ctx.purpose or "").strip()


def _load_mandant_owner_self_names(db: Session, mandant_id: UUID | None) -> frozenset[str]:
    names: set[str] = {hint.lower() for hint in _MANDANT_NAME_HINTS}
    names.add("kai bischoff")
    stmt = select(Mandant).where(Mandant.deleted_at.is_(None))
    if mandant_id:
        stmt = stmt.where(Mandant.id == mandant_id)
    for row in db.execute(stmt).scalars().all():
        company = str(row.company_name or "").strip()
        if company:
            names.add(company.lower())
        first = str(row.owner_first_name or "").strip()
        last = str(row.owner_last_name or "").strip()
        if first and last:
            names.add(f"{first} {last}".lower())
            names.add(f"{last}, {first}".lower())
        if last:
            names.add(last.lower())
        if first:
            names.add(first.lower())
    return frozenset(name for name in names if len(name) >= 2)


def _substantial_counterparty(counterparty_name: str | None) -> bool:
    counterparty = str(counterparty_name or "").strip()
    return len(counterparty) >= 4 and not counterparty.isdigit()


def _label_overlaps_counterparty(
    label: str,
    counterparty_name: str | None,
    counterparty_blob: str | None,
) -> bool:
    label_l = label.strip().lower()
    if not label_l:
        return False
    counterparty_text = f"{counterparty_name or ''} {counterparty_blob or ''}".strip().lower()
    if label_l in counterparty_text or counterparty_text in label_l:
        return True
    if counterparty_name and str(counterparty_name).strip().lower() == label_l:
        return True
    label_tokens = {t for t in re.split(r"[\s,.\-/]+", label_l) if len(t) >= 3}
    counterparty_tokens = {t for t in re.split(r"[\s,.\-/]+", counterparty_text) if len(t) >= 3}
    return bool(label_tokens & counterparty_tokens)


def _purpose_hits_owner_self_name(purpose_blob: str, owner_self_names: frozenset[str]) -> bool:
    if not purpose_blob:
        return False
    if _KAI_BISCHOFF_PATTERN.search(purpose_blob):
        return True
    purpose_l = purpose_blob.lower()
    for name in owner_self_names:
        if len(name) >= 4 and re.search(rf"\b{re.escape(name)}\b", purpose_l):
            return True
    return False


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


def _normalize_payment_direction(direction: str | None) -> str | None:
    d = str(direction or "").strip().lower()
    if d in {"inbound", "incoming", "eingang", "credit"}:
        return "inbound"
    if d in {"outbound", "outgoing", "ausgang", "debit"}:
        return "outbound"
    return None


def resolve_payment_bank_account_id(
    db: Session,
    *,
    bank_account_id: UUID | None,
    counterparty_iban: str | None,
    entity_kind: str | None,
    entity_id: UUID | None,
    counterparty_bic: str | None = None,
    account_holder_name: str | None = None,
    suggested_bank_account: dict | None = None,
) -> UUID | None:
    """Best-effort bank link — delegates to payment_bank_state (single SoT)."""
    state = resolve_payment_bank_state(
        db,
        bank_account_id=bank_account_id,
        counterparty_iban=counterparty_iban,
        counterparty_bic=counterparty_bic,
        account_holder_name=account_holder_name,
        entity_kind=entity_kind,
        entity_id=entity_id,
        suggested_bank_account=suggested_bank_account,
    )
    return state.bank_account_id


_NON_BLOCKING_BANK_REASONS = frozenset({"bank_account_missing", "bank_account_unlinked"})


def _finalize_payment_decision_gates(decision: PaymentDecision) -> None:
    _clear_invoice_entity_conflict(decision)
    decision.blocking_reasons = [
        reason
        for reason in dict.fromkeys(decision.blocking_reasons)
        if reason not in _NON_BLOCKING_BANK_REASONS
    ]
    if decision.matching_status == "matched" and decision.entity_kind and decision.entity_id:
        decision.blocking_reasons = [
            reason
            for reason in decision.blocking_reasons
            if reason not in {"entity_needs_review", "multiple_entity_candidates", "entity_missing"}
        ]
    decision.commit_eligible = payment_commit_eligible_from_fields(
        entity_kind=decision.entity_kind,
        entity_id=decision.entity_id,
        blocking_reasons=decision.blocking_reasons,
        invoice_entity_conflict=decision.invoice_entity_conflict,
    )
    ampel = dict(decision.field_signals.get("ampel") or {})
    ampel["commit"] = "ready" if decision.commit_eligible else "blocked"
    decision.field_signals["ampel"] = ampel


def _confirm_entity_from_linked_bank(
    db: Session,
    decision: PaymentDecision,
    *,
    bank_account_id: UUID | None,
    bb_payload: dict | None = None,
    candidates: list[dict] | None = None,
    manual_override: bool = False,
) -> None:
    """When IBAN/bank is known in DB, bank owner + posting account cross-check confirm entity."""
    if not bank_account_id:
        return
    bank = db.get(BankingAccount, bank_account_id)
    if not bank or bank.deleted_at is not None:
        return
    bank_kind, bank_eid = _entity_from_bank_account(bank)
    if not bank_kind or not bank_eid:
        return

    bb_acct = extract_bb_posting_account(bb_payload)
    inferred_kind = infer_entity_kind_from_posting_account(db, bb_acct) if bb_acct else None
    posting_confirms_bank = not inferred_kind or inferred_kind == bank_kind
    entity_matches_bank = (
        str(decision.entity_kind or "").strip().lower() == bank_kind
        and decision.entity_id == bank_eid
    )

    if entity_matches_bank and posting_confirms_bank:
        decision.entity_kind = bank_kind
        decision.entity_id = bank_eid
        decision.matching_status = "matched"
        decision.match_score = max(float(decision.match_score or 0), 1.0)
        decision.match_source = decision.match_source or "bank_entity_confirmed"
        decision.blocking_reasons = [
            reason
            for reason in decision.blocking_reasons
            if reason not in {"entity_needs_review", "multiple_entity_candidates", "entity_missing"}
        ]
        return

    if posting_confirms_bank and inferred_kind == bank_kind:
        decision.entity_kind = bank_kind
        decision.entity_id = bank_eid
        decision.matching_status = "matched"
        decision.match_score = 1.0
        decision.match_source = "posting_bank_crosscheck"
        decision.blocking_reasons = [
            reason
            for reason in decision.blocking_reasons
            if reason not in {"entity_needs_review", "multiple_entity_candidates", "entity_missing"}
        ]
        return

    if decision.matching_status != "matched" and candidates:
        for cand in candidates:
            if cand.get("kind") == bank_kind and str(cand.get("id")) == str(bank_eid):
                decision.entity_kind = bank_kind
                decision.entity_id = bank_eid
                decision.matching_status = "matched"
                decision.match_score = max(float(cand.get("score") or 0), 1.0)
                decision.match_source = cand.get("source") or "bank_entity_confirmed"
                decision.blocking_reasons = [
                    reason
                    for reason in decision.blocking_reasons
                    if reason not in {"entity_needs_review", "multiple_entity_candidates", "entity_missing"}
                ]
                return

    if manual_override:
        return

    if not entity_matches_bank:
        decision.entity_kind = bank_kind
        decision.entity_id = bank_eid
        decision.matching_status = "matched"
        decision.match_score = 1.0
        decision.match_source = "bank_entity_authoritative"
        decision.blocking_reasons = [
            reason
            for reason in decision.blocking_reasons
            if reason not in {"entity_needs_review", "multiple_entity_candidates", "entity_missing"}
        ]


def _resolve_posting_direction(ctx: PaymentContext) -> str | None:
    norm = _normalize_payment_direction(ctx.direction)
    if norm:
        return norm
    if isinstance(ctx.bb_payload, dict):
        return _normalize_payment_direction(ctx.bb_payload.get("direction"))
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
        "other_contact": "other_contact",
    }
    kind = kind_map.get(str(bank.owner_kind or "").lower())
    return kind, bank.owner_id


def _apply_private_owner_from_counterparty_bank(
    decision: PaymentDecision,
    *,
    db: Session,
    counterparty_bank: BankingAccount | None,
    match_source: str,
    signals: dict,
) -> bool:
    """When counterparty IBAN belongs to Kai Bischoff Inhaber-Privatkonto, match entity there."""
    from app.finanzen.payments.house_accounts import is_inhaber_private_bank

    if not counterparty_bank:
        return False
    if not is_inhaber_private_bank(db, counterparty_bank):
        return False
    kind, entity_id = _entity_from_bank_account(counterparty_bank)
    if not kind or not entity_id:
        return False
    decision.entity_kind = kind
    decision.entity_id = entity_id
    decision.bank_account_id = counterparty_bank.id
    decision.matching_status = "matched"
    decision.match_score = 1.0
    decision.match_source = match_source
    decision.blocking_reasons = [
        reason
        for reason in decision.blocking_reasons
        if reason not in {"entity_needs_review", "multiple_entity_candidates", "entity_missing"}
    ]
    signals["entity_match"] = {"kind": kind, "source": match_source, "score": 1.0}
    signals["counterparty_bank"] = "linked"
    return True


def _resolve_kai_other_contact(db: Session) -> tuple[str | None, UUID | None]:
    for row in db.execute(select(OtherContact).where(OtherContact.deleted_at.is_(None))).scalars().all():
        label = str(row.contact_label or row.firma or row.email or "").strip()
        if _KAI_BISCHOFF_PATTERN.search(label):
            return "other_contact", row.id
    return None, None


def _is_owner_counterparty(ctx: PaymentContext, db: Session) -> bool:
    counterparty = str(ctx.counterparty_name or "").strip()
    if not counterparty:
        return False
    if _KAI_BISCHOFF_PATTERN.search(counterparty):
        return True
    counterparty_l = counterparty.lower()
    for name in _load_mandant_owner_self_names(db, ctx.mandant_id):
        if len(name) >= 4 and re.search(rf"\b{re.escape(name)}\b", counterparty_l):
            return True
    return False


def _apply_owner_other_contact_rule(
    decision: PaymentDecision,
    *,
    db: Session,
    match_source: str,
    signals: dict,
) -> bool:
    kind, entity_id = _resolve_kai_other_contact(db)
    if not kind or not entity_id:
        return False
    decision.entity_kind = kind
    decision.entity_id = entity_id
    decision.matching_status = "matched"
    decision.match_score = 1.0
    decision.match_source = match_source
    decision.blocking_reasons = [
        reason
        for reason in decision.blocking_reasons
        if reason not in {"entity_needs_review", "multiple_entity_candidates", "entity_missing"}
    ]
    signals["entity_match"] = {"kind": kind, "source": match_source, "score": 1.0}
    return True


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
    elif kind == "finanzamt":
        labels.append(str(row.name or ""))
        if row.company:
            labels.append(str(row.company))
        labels.append("Finanzamt")
    return [label for label in labels if len(label.strip()) >= 2]


def _token_matches_in_text(text_l: str, token: str, *, min_len: int = 3) -> bool:
    token = str(token or "").strip().lower()
    if len(token) < min_len:
        return False
    return bool(re.search(rf"\b{re.escape(token)}\b", text_l))


def _compact_alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9äöüß]", "", str(text or "").lower())


def _compact_token_in_text(compact_haystack: str, token: str, *, min_len: int = 4) -> bool:
    token_c = _compact_alnum(token)
    if len(token_c) < min_len:
        return False
    return token_c in compact_haystack


def _score_label_on_blob(
    label: str,
    text_blob: str,
    buzzword_boost: float,
    *,
    counterparty_name: str | None = None,
    min_token_len: int = 3,
) -> float:
    label_clean = label.strip()
    if len(label_clean) < 2 or not text_blob:
        return 0.0
    text_l = text_blob.lower()
    label_l = label_clean.lower()
    counterparty_l = str(counterparty_name or "").strip().lower()
    if counterparty_l and label_l == counterparty_l:
        return 0.98
    if len(label_l) >= 5 and label_l in text_l:
        return min(0.98, 0.82 + buzzword_boost * 0.15)
    if _token_matches_in_text(text_l, label_l, min_len=min_token_len):
        return min(0.98, 0.82 + buzzword_boost * 0.15)
    tokens = [t for t in re.split(r"[\s,.\-/]+", label_l) if len(t) >= min_token_len]
    if not tokens:
        return 0.0
    hits = sum(1 for t in tokens if _token_matches_in_text(text_l, t, min_len=min_token_len))
    if hits > 0:
        ratio = hits / len(tokens)
        return min(0.88, 0.55 + ratio * 0.25 + buzzword_boost * 0.1)

    # Punctuation-insensitive fallback (N26 Presentment: MO.PLA ↔ MoPla Solutions GmbH).
    compact_haystack = _compact_alnum(text_l)
    if not compact_haystack:
        return 0.0
    compact_label = _compact_alnum(label_l)
    if len(compact_label) >= 5 and compact_label in compact_haystack:
        return min(0.98, 0.84 + buzzword_boost * 0.12)
    compact_tokens = [t for t in re.split(r"[\s,.\-/]+", label_l) if len(_compact_alnum(t)) >= 4]
    if compact_tokens:
        first_c = _compact_alnum(compact_tokens[0])
        if len(first_c) >= 4 and first_c in compact_haystack:
            return min(0.98, 0.90 + buzzword_boost * 0.08)
        compact_hits = sum(1 for t in compact_tokens if _compact_token_in_text(compact_haystack, t))
        if compact_hits > 0:
            ratio = compact_hits / len(compact_tokens)
            return min(0.90, 0.72 + ratio * 0.15 + buzzword_boost * 0.08)
    return 0.0


def _score_entity_label(
    label: str,
    *,
    counterparty_blob: str,
    purpose_blob: str,
    buzzword_boost: float,
    counterparty_name: str | None,
    entity_kind: str,
    owner_self_names: frozenset[str],
) -> float:
    counterparty_score = _score_label_on_blob(
        label,
        counterparty_blob,
        buzzword_boost,
        counterparty_name=counterparty_name,
        min_token_len=3,
    )
    purpose_score = 0.0
    if purpose_blob:
        purpose_score = _score_label_on_blob(
            label,
            purpose_blob,
            buzzword_boost,
            counterparty_name=counterparty_name,
            min_token_len=4,
        )
        substantial_counterparty = _substantial_counterparty(counterparty_name)
        overlaps_counterparty = _label_overlaps_counterparty(
            label,
            counterparty_name,
            counterparty_blob,
        )
        if substantial_counterparty and not overlaps_counterparty:
            if purpose_score > 0 and counterparty_score == 0:
                purpose_score = 0.0
        if entity_kind in _EXTERNAL_ENTITY_KINDS:
            if _purpose_hits_owner_self_name(purpose_blob, owner_self_names):
                if substantial_counterparty and not overlaps_counterparty and counterparty_score == 0:
                    purpose_score = 0.0
    return max(counterparty_score, purpose_score)


def _score_label_in_text(
    label: str,
    text_blob: str,
    buzzword_boost: float,
    *,
    counterparty_name: str | None = None,
) -> float:
    return _score_label_on_blob(
        label,
        text_blob,
        buzzword_boost,
        counterparty_name=counterparty_name,
        min_token_len=3,
    )


def _is_privateinlage_context(ctx: PaymentContext) -> bool:
    purpose = str(ctx.purpose or "")
    counterparty = str(ctx.counterparty_name or "")
    if not _PRIVATEINLAGE_PATTERN.search(purpose):
        return False
    dir_norm = _normalize_payment_direction(ctx.direction)
    if dir_norm and dir_norm != "inbound":
        return False
    if _KAI_BISCHOFF_PATTERN.search(counterparty) or _KAI_BISCHOFF_PATTERN.search(purpose):
        return True
    return bool(_PRIVATEINLAGE_PATTERN.search(purpose) and dir_norm == "inbound")


def _is_privatentnahme_context(ctx: PaymentContext) -> bool:
    purpose = str(ctx.purpose or "")
    counterparty = str(ctx.counterparty_name or "")
    if not _PRIVATENTNAHME_PATTERN.search(purpose):
        return False
    dir_norm = _normalize_payment_direction(ctx.direction)
    if dir_norm and dir_norm != "outbound":
        return False
    if _KAI_BISCHOFF_PATTERN.search(counterparty) or _KAI_BISCHOFF_PATTERN.search(purpose):
        return True
    return bool(_PRIVATENTNAHME_PATTERN.search(purpose) and dir_norm == "outbound")


def _is_atm_cash_withdrawal_context(ctx: PaymentContext) -> bool:
    return is_atm_cash_withdrawal(**atm_detection_context_from_payment_context(ctx))


def _is_n26_credit_repayment_context(ctx: PaymentContext) -> bool:
    if _normalize_payment_direction(ctx.direction) == "inbound":
        return False
    purpose = str(ctx.purpose or "")
    counterparty = str(ctx.counterparty_name or "")
    if _N26_CREDIT_REPAYMENT_PATTERN.search(purpose):
        return True
    if _N26_CREDIT_COUNTERPARTY_PATTERN.search(counterparty) and re.search(
        r"consumer\s+credit|repayment|rückzahlung|kredit",
        purpose,
        re.I,
    ):
        return True
    return False


def _is_n26_bank_fee_context(ctx: PaymentContext) -> bool:
    if _normalize_payment_direction(ctx.direction) == "inbound":
        return False
    purpose = str(ctx.purpose or "")
    counterparty = str(ctx.counterparty_name or "").strip().lower()
    if _N26_BANK_FEE_PATTERN.search(purpose):
        return True
    if counterparty in {"n26", "n26 bank gmbh"} and re.search(
        r"mitgliedschaft|dispokredit|gebühr|fee",
        purpose,
        re.I,
    ):
        return True
    return counterparty == "n26" and "metal" in purpose.lower()


def _is_microsoft_o365_context(ctx: PaymentContext) -> bool:
    if _normalize_payment_direction(ctx.direction) == "inbound":
        return False
    counterparty = str(ctx.counterparty_name or "")
    purpose = str(ctx.purpose or "")
    if _MICROSOFT_COUNTERPARTY_PATTERN.search(counterparty):
        return True
    return bool(_MICROSOFT_PURPOSE_PATTERN.search(purpose))


def _resolve_n26_supplier(db: Session) -> tuple[str | None, UUID | None]:
    row = db.execute(
        select(Supplier)
        .where(
            Supplier.deleted_at.is_(None),
            or_(
                func.lower(Supplier.company).contains("n26"),
                func.lower(Supplier.name).contains("n26"),
            ),
        )
        .order_by(Supplier.updated_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row:
        return "lieferant", row.id
    return None, None


def _resolve_mopla_supplier(db: Session) -> tuple[str | None, UUID | None]:
    row = db.execute(
        select(Supplier)
        .where(
            Supplier.deleted_at.is_(None),
            or_(
                func.lower(Supplier.company).ilike("%MoPla%"),
                func.lower(Supplier.name).ilike("%MoPla%"),
            ),
        )
        .order_by(Supplier.updated_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row:
        return "lieferant", row.id
    return None, None


def _apply_supplier_entity_rule(
    decision: PaymentDecision,
    *,
    supplier_kind: str | None,
    supplier_id: UUID | None,
    match_source: str,
    signals: dict,
) -> bool:
    if not supplier_kind or not supplier_id:
        return False
    decision.entity_kind = supplier_kind
    decision.entity_id = supplier_id
    decision.matching_status = "matched"
    decision.match_score = 0.98
    decision.match_source = match_source
    decision.blocking_reasons = [
        reason
        for reason in decision.blocking_reasons
        if reason not in {"entity_needs_review", "multiple_entity_candidates", "entity_missing"}
    ]
    signals["entity_match"] = {"kind": supplier_kind, "source": match_source, "score": 0.98}
    return True


def _is_mopla_context(ctx: PaymentContext) -> bool:
    if _normalize_payment_direction(ctx.direction) == "inbound":
        return False
    blob = f"{ctx.counterparty_name or ''}\n{ctx.purpose or ''}"
    return bool(_MOPLA_PATTERN.search(blob))


def _resolve_microsoft_supplier(db: Session) -> tuple[str | None, UUID | None]:
    row = db.execute(
        select(Supplier)
        .where(
            Supplier.deleted_at.is_(None),
            or_(
                func.lower(Supplier.name).contains("microsoft"),
                func.lower(Supplier.company).contains("microsoft"),
            ),
        )
        .order_by(Supplier.updated_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row:
        return "lieferant", row.id
    return None, None


def _apply_mandant_entity_rule(
    decision: PaymentDecision,
    *,
    db: Session,
    ctx: PaymentContext,
    match_source: str,
    signals: dict,
) -> bool:
    mandant_kind, mandant_eid = _resolve_primary_mandant(db, ctx)
    if not mandant_kind or not mandant_eid:
        return False
    decision.entity_kind = mandant_kind
    decision.entity_id = mandant_eid
    decision.matching_status = "matched"
    decision.match_score = 0.98
    decision.match_source = match_source
    decision.blocking_reasons = [
        reason
        for reason in decision.blocking_reasons
        if reason not in {"entity_needs_review", "multiple_entity_candidates", "entity_missing"}
    ]
    signals["entity_match"] = {"kind": mandant_kind, "source": match_source, "score": 0.98}
    return True


def _resolve_primary_mandant(db: Session, ctx: PaymentContext) -> tuple[str | None, UUID | None]:
    if ctx.mandant_id:
        row = db.get(Mandant, ctx.mandant_id)
        if row and row.deleted_at is None:
            return "mandant", row.id
    for hint in _MANDANT_NAME_HINTS:
        row = db.execute(
            select(Mandant)
            .where(Mandant.deleted_at.is_(None), func.lower(Mandant.company_name).contains(hint))
            .order_by(Mandant.updated_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if row:
            return "mandant", row.id
    row = db.execute(
        select(Mandant).where(Mandant.deleted_at.is_(None)).order_by(Mandant.updated_at.desc()).limit(1)
    ).scalar_one_or_none()
    if row:
        return "mandant", row.id
    return None, None


def _collect_buzzword_entity_candidates(
    db: Session,
    text_blob: str,
    *,
    mandant_id: UUID | None = None,
    counterparty_name: str | None = None,
    counterparty_blob: str | None = None,
    purpose_blob: str | None = None,
    owner_self_names: frozenset[str] | None = None,
) -> list[dict]:
    if not text_blob or len(text_blob.strip()) < 3:
        return []
    buzzword_boost = _buzzword_weight(text_blob, db)
    counterparty_track = str(counterparty_blob or "").strip()
    purpose_track = str(purpose_blob or "").strip()
    self_names = owner_self_names or frozenset()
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

    def _score(kind: str, label: str) -> float:
        return _score_entity_label(
            label,
            counterparty_blob=counterparty_track,
            purpose_blob=purpose_track,
            buzzword_boost=buzzword_boost,
            counterparty_name=counterparty_name,
            entity_kind=kind,
            owner_self_names=self_names,
        )

    for row in db.execute(select(Customer).where(Customer.deleted_at.is_(None))).scalars().all():
        for label in _entity_label_variants("kunde", row):
            _add("kunde", row.id, label, _score("kunde", label))

    for row in db.execute(select(Supplier).where(Supplier.deleted_at.is_(None))).scalars().all():
        for label in _entity_label_variants("lieferant", row):
            _add("lieferant", row.id, label, _score("lieferant", label))

    for row in db.execute(select(Contractor).where(Contractor.deleted_at.is_(None))).scalars().all():
        for label in _entity_label_variants("subunternehmer", row):
            _add("subunternehmer", row.id, label, _score("subunternehmer", label))

    mandant_stmt = select(Mandant).where(Mandant.deleted_at.is_(None))
    if mandant_id:
        mandant_stmt = mandant_stmt.where(Mandant.id == mandant_id)
    for row in db.execute(mandant_stmt).scalars().all():
        for label in _entity_label_variants("mandant", row):
            _add("mandant", row.id, label, _score("mandant", label))

    finanzamt_stmt = select(Finanzamt).where(Finanzamt.deleted_at.is_(None))
    if mandant_id:
        finanzamt_stmt = finanzamt_stmt.where(Finanzamt.mandant_id == mandant_id)
    fa_boost = 0.15 if re.search(r"finanzamt|landesamt|steuerkasse", text_blob, re.I) else 0.0
    for row in db.execute(finanzamt_stmt).scalars().all():
        for label in _entity_label_variants("finanzamt", row):
            score = min(0.98, _score("finanzamt", label) + fa_boost)
            _add("finanzamt", row.id, label, score)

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
    for segment in re.split(r"[/\s,;]+", purpose):
        token = segment.strip()
        if _ASKB_OUTGOING_INVOICE_REF.fullmatch(token) and token not in refs:
            refs.append(token)
    return refs


def _customer_entity_from_recipient(db: Session, row: DocumentInvoice) -> tuple[str | None, UUID | None, str]:
    label = str(row.recipient_company or row.recipient_name or "").strip()
    if len(label) < 3:
        return None, None, ""
    customer = db.execute(
        select(Customer).where(
            Customer.deleted_at.is_(None),
            func.lower(Customer.company_name) == label.lower(),
        )
    ).scalar_one_or_none()
    if customer is None:
        customer = db.execute(
            select(Customer).where(
                Customer.deleted_at.is_(None),
                Customer.company_name.ilike(f"{label[:32]}%"),
            )
        ).scalar_one_or_none()
    if customer is None:
        return None, None, ""
    return "kunde", customer.id, customer.company_name or label


def _invoice_entity_from_row(db: Session, row: DocumentInvoice) -> tuple[str | None, UUID | None, str]:
    sender_type = str(row.sender_type or "").lower()
    invoice_type = str(row.invoice_type or "").lower()
    if sender_type in {"mandant"} or invoice_type == "outgoing":
        kind, eid, label = _customer_entity_from_recipient(db, row)
        if kind and eid:
            return kind, eid, label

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


def _is_ambiguous_invoice_ref(ref: str) -> bool:
    """Short numeric refs like 9/2025 match many invoice_nr substrings — never use for entity."""
    token = str(ref or "").strip()
    return bool(re.fullmatch(r"\d{1,4}/\d{4}", token))


def _invoice_text_blob(row: DocumentInvoice) -> str:
    parts = [
        row.invoices_text_original,
        row.invoice_text_german,
        row.sender_name,
        row.sender_company,
        row.sender_street,
        row.sender_email,
        row.notes,
    ]
    return " ".join(str(p) for p in parts if p)


def _invoice_text_contains_iban(row: DocumentInvoice, iban: str | None) -> bool:
    norm = normalize_iban(iban)
    if not norm:
        return False
    raw = _invoice_text_blob(row)
    compact = re.sub(r"\s+", "", raw.upper())
    if norm in compact:
        return True
    grouped = " ".join(norm[i : i + 4] for i in range(0, len(norm), 4))
    return grouped.upper() in raw.upper()


def _invoice_candidate_confirmed(
    db: Session,
    row: DocumentInvoice,
    *,
    counterparty_iban: str | None,
    entity_kind: str | None,
    entity_id: UUID | None,
) -> bool:
    """RG-NR filter: keep hint only when sender matches IBAN entity or IBAN is on the invoice."""
    if not entity_kind or not entity_id:
        return True
    inv_kind, inv_eid, _ = _invoice_entity_from_row(db, row)
    if (
        inv_kind
        and inv_eid
        and str(inv_kind) == str(entity_kind)
        and str(inv_eid) == str(entity_id)
    ):
        return True
    return _invoice_text_contains_iban(row, counterparty_iban)


def _match_invoice_by_purpose(
    db: Session,
    purpose: str | None,
    *,
    mandant_id: UUID | None = None,
    counterparty_iban: str | None = None,
    entity_kind: str | None = None,
    entity_id: UUID | None = None,
) -> list[dict]:
    refs = _extract_invoice_refs(purpose)
    if not refs:
        return []
    candidates: list[dict] = []
    for ref in refs[:5]:
        ref_norm = str(ref or "").strip()
        if len(ref_norm) < 3:
            continue
        stmt = select(DocumentInvoice).where(
            DocumentInvoice.deleted_at.is_(None),
            func.lower(func.trim(DocumentInvoice.invoice_nr)) == ref_norm.lower(),
        )
        if mandant_id:
            stmt = stmt.where(DocumentInvoice.mandant_id == mandant_id)
        rows = db.execute(stmt.limit(5)).scalars().all()
        if _is_ambiguous_invoice_ref(ref_norm) and len(rows) != 1:
            continue
        for row in rows:
            if not _invoice_candidate_confirmed(
                db,
                row,
                counterparty_iban=counterparty_iban,
                entity_kind=entity_kind,
                entity_id=entity_id,
            ):
                continue
            kind, eid, label = _invoice_entity_from_row(db, row)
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
    iban_entity_kind: str | None = None
    iban_entity_id: UUID | None = None
    if counterparty_bank:
        iban_entity_kind, iban_entity_id = _entity_from_bank_account(counterparty_bank)
        if iban_entity_kind and iban_entity_id:
            label = counterparty_bank.account_holder_name or ctx.counterparty_name or iban_entity_kind
            bank_candidates.append(
                {
                    "kind": iban_entity_kind,
                    "id": str(iban_entity_id),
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

    counterparty_blob = _counterparty_text_blob(ctx, account_holder=holder)
    purpose_blob = _purpose_text_blob(ctx)
    owner_self_names = _load_mandant_owner_self_names(db, ctx.mandant_id)
    counterparty_name = _normalize_counterparty_name(ctx.counterparty_name)

    for cand in _collect_buzzword_entity_candidates(
        db,
        text_blob,
        mandant_id=ctx.mandant_id,
        counterparty_name=counterparty_name,
        counterparty_blob=counterparty_blob,
        purpose_blob=purpose_blob,
        owner_self_names=owner_self_names,
    ):
        entity_candidates.append(cand)

    invoice_candidates = _match_invoice_by_purpose(
        db,
        ctx.purpose,
        mandant_id=ctx.mandant_id,
        counterparty_iban=counterparty_iban,
        entity_kind=iban_entity_kind,
        entity_id=iban_entity_id,
    )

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


def _fill_entity_from_candidate(decision: PaymentDecision, cand: dict) -> None:
    """Prematch-Vorschlag: Top-Kandidat in Entitätsfelder schreiben (Status darf needs_review bleiben)."""
    if not cand:
        return
    kind = cand.get("kind")
    if kind:
        decision.entity_kind = str(kind)
    cid = cand.get("id")
    if cid:
        try:
            decision.entity_id = UUID(str(cid))
        except (ValueError, TypeError):
            decision.entity_id = None
    if cand.get("source"):
        decision.match_source = cand.get("source")
    if cand.get("bank_account_id") and not decision.bank_account_id:
        try:
            decision.bank_account_id = UUID(str(cand["bank_account_id"]))
        except (ValueError, TypeError):
            pass
    if cand.get("invoice_id") and not decision.invoice_id:
        try:
            decision.invoice_id = UUID(str(cand["invoice_id"]))
        except (ValueError, TypeError):
            pass
        decision.invoice_nr_extracted = cand.get("invoice_nr") or cand.get("reference")
        decision.invoice_match_confidence = Decimal("0.92")


def _candidate_authority_rank(source: str | None) -> int:
    src = str(source or "").strip().lower()
    if src in {"counterparty_iban", "manual"}:
        return 100
    if src.startswith("bank_entity_") or src.startswith("rule_"):
        return 90
    if src == "invoice_reference":
        return 40
    if src == "buzzword_db":
        return 30
    return 50


def _entity_status_candidates(candidates: list[dict]) -> list[dict]:
    """Invoice hints compete separately — not as entity multimatch peers."""
    return [c for c in candidates if str(c.get("source") or "") != "invoice_reference"]


def _should_prefill_entity_from_candidate(cand: dict) -> bool:
    source = str(cand.get("source") or "").strip()
    score = float(cand.get("score") or 0)
    if score >= MATCH_THRESHOLD:
        return True
    if source == "buzzword_db":
        return False
    return source in _PREFILL_REVIEW_SOURCES or source.startswith("bank_entity_")


def _apply_single_strong_candidate(decision: PaymentDecision, cand: dict) -> None:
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


def _apply_candidate_status(decision: PaymentDecision, candidates: list[dict], *, manual: bool) -> None:
    status_candidates = _entity_status_candidates(candidates)
    strong = [c for c in status_candidates if float(c.get("score") or 0) >= MATCH_THRESHOLD]
    review = [c for c in status_candidates if REVIEW_THRESHOLD <= float(c.get("score") or 0) < MATCH_THRESHOLD]

    if manual and decision.entity_id:
        decision.matching_status = "matched"
        decision.match_score = 1.0
        decision.match_source = "manual"
        decision.blocking_reasons = [
            reason
            for reason in decision.blocking_reasons
            if reason
            not in {
                "entity_needs_review",
                "multiple_entity_candidates",
                "entity_missing",
                "invoice_entity_conflict",
            }
        ]
        decision.invoice_entity_conflict = False
        return

    if len(strong) >= 2:
        ranked = sorted(
            strong,
            key=lambda c: (
                -float(c.get("score") or 0),
                -_candidate_authority_rank(c.get("source")),
            ),
        )
        top = ranked[0]
        second = ranked[1]
        top_score = float(top.get("score") or 0)
        second_score = float(second.get("score") or 0)
        top_source = str(top.get("source") or "")
        clear_winner = (
            top_source in {"counterparty_iban", "manual"}
            or (top_score >= 1.0 and top_source in _AUTHORITATIVE_ENTITY_SOURCES)
            or top_score - second_score >= _CANDIDATE_TIE_BREAK_GAP
        )
        if clear_winner:
            _apply_single_strong_candidate(decision, top)
            return
        decision.matching_status = "needs_review"
        decision.match_score = top_score
        decision.match_source = top.get("source")
        _fill_entity_from_candidate(decision, top)
        if "multiple_entity_candidates" not in decision.blocking_reasons:
            decision.blocking_reasons.append("multiple_entity_candidates")
        if "entity_needs_review" not in decision.blocking_reasons:
            decision.blocking_reasons.append("entity_needs_review")
        return

    if len(strong) == 1:
        cand = strong[0]
        _apply_single_strong_candidate(decision, cand)
        return

    if review:
        decision.matching_status = "needs_review"
        decision.match_score = float(review[0]["score"])
        decision.match_source = review[0].get("source")
        if _should_prefill_entity_from_candidate(review[0]):
            _fill_entity_from_candidate(decision, review[0])
        if "entity_needs_review" not in decision.blocking_reasons:
            decision.blocking_reasons.append("entity_needs_review")
        return

    decision.matching_status = "unmatched"
    decision.match_score = float(candidates[0]["score"]) if candidates else None
    decision.match_source = None
    if candidates and float(candidates[0].get("score") or 0) >= 0.5:
        top = candidates[0]
        if _should_prefill_entity_from_candidate(top):
            _fill_entity_from_candidate(decision, top)
            decision.match_source = top.get("source")
    if "entity_missing" not in decision.blocking_reasons:
        decision.blocking_reasons.append("entity_missing")


def _entity_match_is_authoritative(decision: PaymentDecision, *, manual_override: bool = False) -> bool:
    if manual_override or str(decision.match_source or "") == "manual":
        return True
    source = str(decision.match_source or "")
    if source in _AUTHORITATIVE_ENTITY_SOURCES:
        return True
    if decision.bank_account_id and float(decision.match_score or 0) >= 1.0:
        return True
    return float(decision.match_score or 0) >= 1.0 and source == "counterparty_iban"


def _clear_invoice_entity_conflict(decision: PaymentDecision) -> None:
    """Invoice hints from Verwendungszweck never block IBAN/manual entity."""
    decision.invoice_entity_conflict = False
    decision.blocking_reasons = [
        reason for reason in decision.blocking_reasons if reason != "invoice_entity_conflict"
    ]


def validate_payment_decision(
    decision: PaymentDecision,
    abgleich: dict,
    *,
    manual_override: bool = False,
) -> None:
    """Step 5: invoice reference is hint-only — IBAN/manual entity is authoritative."""
    invoice_candidates = abgleich.get("invoice_candidates") or []
    if not invoice_candidates:
        decision.field_signals["invoice"] = "none"
        _clear_invoice_entity_conflict(decision)
        return

    top_invoice = invoice_candidates[0]
    inv_kind = top_invoice.get("kind")
    inv_id = top_invoice.get("id")
    invoice_hint = {
        "invoice_id": top_invoice.get("invoice_id"),
        "invoice_nr": top_invoice.get("invoice_nr"),
        "reference": top_invoice.get("reference"),
    }

    _clear_invoice_entity_conflict(decision)

    entity_matches_invoice = (
        decision.entity_id
        and inv_kind
        and inv_id
        and str(decision.entity_kind) == str(inv_kind)
        and str(decision.entity_id) == str(inv_id)
    )

    if top_invoice.get("invoice_id") and not decision.invoice_id and entity_matches_invoice:
        try:
            decision.invoice_id = UUID(str(top_invoice["invoice_id"]))
        except (ValueError, TypeError):
            pass
        decision.invoice_nr_extracted = top_invoice.get("invoice_nr") or top_invoice.get("reference")
        decision.invoice_match_confidence = Decimal("0.92")
        decision.invoice_hint = invoice_hint
        decision.field_signals["invoice"] = "matched" if decision.invoice_id else "hint"
        return

    if decision.entity_id and inv_kind and inv_id and not entity_matches_invoice:
        decision.invoice_hint = invoice_hint
        decision.field_signals["invoice"] = "hint"
        return

    if manual_override and top_invoice.get("invoice_id"):
        decision.invoice_hint = invoice_hint
    decision.field_signals["invoice"] = "matched" if decision.invoice_id else "hint"


def evaluate_payment(ctx: PaymentContext, db: Session) -> PaymentDecision:
    """Steps 2–6 orchestrator."""
    decision = PaymentDecision()
    signals: dict = {}
    blocking: list[str] = []

    own_iban = _resolve_own_iban(ctx)
    from app.finanzen.payments.house_accounts import resolve_own_house_bank

    house = resolve_own_house_bank(
        db,
        own_iban=own_iban or ctx.own_iban,
        queue_id=ctx.queue_id,
        bb_payload=ctx.bb_payload,
    )
    if house:
        decision.own_bank_account_id = house.own_bank_account_id
        decision.mandant_id = house.mandant_id or ctx.mandant_id
        decision.own_iban = house.own_iban
        decision.own_bic = house.own_bic
        decision.own_account_holder = house.own_account_holder
        signals["own_bank"] = house.source
    elif own_iban:
        own_bank = _match_bank_by_iban(db, own_iban)
        if own_bank and str(own_bank.owner_kind or "").strip().lower() == "mandant":
            decision.own_bank_account_id = own_bank.id
            decision.mandant_id = own_bank.owner_id
            decision.own_iban = own_bank.iban
            decision.own_bic = own_bank.bic
            decision.own_account_holder = own_bank.account_holder_name
            signals["own_bank"] = "linked"
        else:
            decision.own_iban = own_iban
            signals["own_bank"] = "unknown_in_db"
    else:
        signals["own_bank"] = "none"

    abgleich = run_payment_abgleich(ctx, db)
    decision.abgleich = abgleich

    entity_candidates: list[dict] = list(abgleich.get("entity_candidates") or [])
    candidates: list[dict] = sorted(
        entity_candidates,
        key=lambda c: float(c.get("score") or 0),
        reverse=True,
    )

    counterparty_iban = normalize_iban(ctx.counterparty_iban)
    counterparty_bank = _match_bank_by_iban(db, counterparty_iban) if counterparty_iban else None

    existing_entscheidung: dict[str, Any] = dict(ctx.existing_entscheidung or {})
    manual = bool(
        existing_entscheidung.get("manual_override")
        and ctx.entity_kind_override
        and ctx.entity_id_override
        and str(ctx.entity_kind_override).strip() not in {"", "unknown"}
    )
    manual_kind = bool(
        existing_entscheidung.get("manual_override")
        and ctx.entity_kind_override
        and not ctx.entity_id_override
        and str(ctx.entity_kind_override).strip() not in {"", "unknown"}
    )

    privateinlage_ctx = _is_privateinlage_context(ctx)
    privatentnahme_ctx = _is_privatentnahme_context(ctx)
    atm_cash_withdrawal_ctx = _is_atm_cash_withdrawal_context(ctx)
    private_owner_source = (
        "rule_privateinlage_private_owner"
        if privateinlage_ctx
        else "rule_privatentnahme_private_owner"
    )

    if (privateinlage_ctx or privatentnahme_ctx) and _apply_private_owner_from_counterparty_bank(
        decision,
        db=db,
        counterparty_bank=counterparty_bank,
        match_source=private_owner_source,
        signals=signals,
    ):
        pass
    elif manual:
        decision.entity_kind = ctx.entity_kind_override
        decision.entity_id = ctx.entity_id_override
        decision.match_score = 1.0
        decision.match_source = "manual"
        decision.matching_status = "matched"
        decision.invoice_entity_conflict = False
        decision.blocking_reasons = [
            reason
            for reason in decision.blocking_reasons
            if reason
            not in {
                "entity_needs_review",
                "multiple_entity_candidates",
                "entity_missing",
                "invoice_entity_conflict",
            }
        ]
        signals["entity_match"] = {"kind": ctx.entity_kind_override, "source": "manual", "score": 1.0}
    elif privateinlage_ctx:
        if not _apply_owner_other_contact_rule(
            decision, db=db, match_source="rule_privateinlage_owner", signals=signals
        ) and not decision.entity_id:
            _apply_candidate_status(decision, candidates, manual=False)
    elif privatentnahme_ctx:
        if not _apply_owner_other_contact_rule(
            decision, db=db, match_source="rule_privatentnahme_owner", signals=signals
        ) and not decision.entity_id:
            _apply_candidate_status(decision, candidates, manual=False)
    elif atm_cash_withdrawal_ctx:
        if _apply_owner_other_contact_rule(
            decision, db=db, match_source="rule_atm_privatentnahme", signals=signals
        ):
            signals["atm_cash_withdrawal"] = True
        elif not decision.entity_id:
            _apply_candidate_status(decision, candidates, manual=False)
    elif _normalize_payment_direction(ctx.direction) == "outbound" and _is_owner_counterparty(ctx, db):
        if not _apply_owner_other_contact_rule(
            decision, db=db, match_source="rule_outbound_owner_transfer", signals=signals
        ) and not decision.entity_id:
            _apply_candidate_status(decision, candidates, manual=False)
    elif _is_n26_credit_repayment_context(ctx):
        if not _apply_mandant_entity_rule(
            decision, db=db, ctx=ctx, match_source="rule_n26_credit_mandant", signals=signals
        ) and not decision.entity_id:
            _apply_candidate_status(decision, candidates, manual=False)
    elif _is_n26_bank_fee_context(ctx):
        supplier_kind, supplier_id = _resolve_n26_supplier(db)
        if not _apply_supplier_entity_rule(
            decision,
            supplier_kind=supplier_kind,
            supplier_id=supplier_id,
            match_source="rule_n26_bank_fee_lieferant",
            signals=signals,
        ) and not decision.entity_id:
            _apply_candidate_status(decision, candidates, manual=False)
    elif _is_mopla_context(ctx):
        supplier_kind, supplier_id = _resolve_mopla_supplier(db)
        if not _apply_supplier_entity_rule(
            decision,
            supplier_kind=supplier_kind,
            supplier_id=supplier_id,
            match_source="rule_mopla_dticket",
            signals=signals,
        ) and not decision.entity_id:
            _apply_candidate_status(decision, candidates, manual=False)
    elif _is_microsoft_o365_context(ctx):
        supplier_kind, supplier_id = _resolve_microsoft_supplier(db)
        if supplier_kind and supplier_id:
            decision.entity_kind = supplier_kind
            decision.entity_id = supplier_id
            decision.matching_status = "matched"
            decision.match_score = 0.98
            decision.match_source = "rule_microsoft_o365"
            decision.blocking_reasons = [
                reason
                for reason in decision.blocking_reasons
                if reason not in {"entity_needs_review", "multiple_entity_candidates", "entity_missing"}
            ]
            signals["entity_match"] = {
                "kind": supplier_kind,
                "source": "rule_microsoft_o365",
                "score": 0.98,
            }
        elif not decision.entity_id:
            _apply_candidate_status(decision, candidates, manual=False)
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

    if (
        not manual
        and decision.entity_kind == "mandant"
        and (_is_owner_counterparty(ctx, db) or privateinlage_ctx or privatentnahme_ctx)
    ):
        _apply_owner_other_contact_rule(
            decision,
            db=db,
            match_source="rule_owner_not_mandant",
            signals=signals,
        )

    dir_norm = _normalize_payment_direction(ctx.direction)
    if dir_norm:
        decision.entity_role = "sender" if dir_norm == "inbound" else "recipient"
    else:
        blocking.append("direction_missing")

    linked_bank_id = ctx.bank_account_id_override
    if linked_bank_id:
        decision.bank_account_id = linked_bank_id
        signals["counterparty_bank"] = "linked_manual"

    bank_state = resolve_payment_bank_state(
        db,
        bank_account_id=decision.bank_account_id,
        counterparty_iban=counterparty_iban,
        counterparty_bic=ctx.counterparty_bic,
        account_holder_name=ctx.counterparty_name,
        entity_kind=decision.entity_kind,
        entity_id=decision.entity_id,
        suggested_bank_account=decision.suggested_bank_account,
    )
    if bank_state.bank_account_id:
        decision.bank_account_id = bank_state.bank_account_id
        signals["counterparty_bank"] = bank_state.source or "linked"
    elif not decision.bank_account_id and counterparty_bank:
        decision.bank_account_id = counterparty_bank.id
        signals["counterparty_bank"] = signals.get("counterparty_bank") or "counterparty_iban"
    _confirm_entity_from_linked_bank(
        db,
        decision,
        bank_account_id=decision.bank_account_id,
        bb_payload=ctx.bb_payload,
        candidates=candidates,
        manual_override=manual,
    )
    validate_payment_decision(decision, abgleich, manual_override=manual)
    _clear_invoice_entity_conflict(decision)
    if not decision.bank_account_id and decision.entity_id and counterparty_iban:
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

    decision.match_candidates = _entity_status_candidates(candidates)[:12]
    decision.field_signals = {**signals, **decision.field_signals}
    decision.blocking_reasons = list(dict.fromkeys(blocking + decision.blocking_reasons))

    invoice_status = decision.field_signals.get("invoice", "none")
    if decision.field_signals.get("atm_cash_withdrawal"):
        bank_status = "not_required"
    else:
        bank_status = "linked" if decision.bank_account_id else ("suggested" if decision.suggested_bank_account else "missing")
    entity_status = decision.matching_status
    decision.field_signals["ampel"] = {
        "entity": entity_status,
        "bank": bank_status,
        "invoice": invoice_status,
        "commit": "blocked",
    }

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

    posting_direction = _resolve_posting_direction(ctx) or ctx.direction
    posting_existing = (
        str(ctx.bb_posting_account_override or "").strip()
        or extract_bb_posting_account(ctx.bb_payload)
        or None
    )
    posting_patch = resolve_posting_account_suggestion(
        db,
        purpose=ctx.purpose,
        counterparty_name=ctx.counterparty_name,
        counterparty_iban=ctx.counterparty_iban,
        account_holder_name=ctx.account_holder_name,
        direction=posting_direction,
        entity_kind=decision.entity_kind,
        entity_id=decision.entity_id,
        invoice_id=decision.invoice_id,
        invoice_entity_conflict=decision.invoice_entity_conflict,
        manual_override=ctx.bb_posting_account_manual_override,
        existing_account=posting_existing,
        bb_payload=ctx.bb_payload,
    )
    if posting_patch.get("bb_posting_account"):
        decision.bb_posting_account = posting_patch["bb_posting_account"]
        decision.bb_posting_account_source = posting_patch.get("bb_posting_account_source")
        decision.bb_posting_account_confidence = posting_patch.get("bb_posting_account_confidence")
        signals["bb_posting_account"] = decision.bb_posting_account_source or "suggested"

    _finalize_payment_decision_gates(decision)

    decision.entscheidung = {
        "entity_kind": decision.entity_kind,
        "entity_id": str(decision.entity_id) if decision.entity_id else None,
        "entity_label": _entity_label(db, decision.entity_kind, decision.entity_id),
        "bank_account_id": str(decision.bank_account_id) if decision.bank_account_id else None,
        "own_bank_account_id": str(decision.own_bank_account_id) if decision.own_bank_account_id else None,
        "mandant_id": str(decision.mandant_id) if decision.mandant_id else None,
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
        "bb_posting_account": decision.bb_posting_account,
        "bb_posting_account_source": decision.bb_posting_account_source,
        "bb_posting_account_confidence": decision.bb_posting_account_confidence,
        "manual_posting_override": ctx.bb_posting_account_manual_override,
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
