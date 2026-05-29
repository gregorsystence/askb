"""Buchungskonto suggestion for payment stage items."""
from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_invoice import DocumentInvoice
from app.models.finanzen import PaymentPostingAccount
from app.services.payment_atm_detect import is_atm_cash_withdrawal
from app.services.iban_utils import normalize_iban

_PRIVATENTNAHME_PATTERN = re.compile(r"privatentnahme", re.I)
_PRIVATEINLAGE_PATTERN = re.compile(r"privateinlage", re.I)
_RG_NR_PATTERN = re.compile(r"rg[-\s]?nr\s*([0-9][0-9/\-]{2,24})", re.I)
_KAI_BISCHOFF_PATTERN = re.compile(r"kai\s+bischoff", re.I)
_FINANZAMT_COUNTERPARTY_PATTERN = re.compile(r"finanzamt|landesamt|steuerkasse|kasse\s+nord", re.I)
_MOPLA_TRAVEL_PATTERN = re.compile(r"mo\.?pla|mopla\s*bewegt|d-ticket|deutschland\s*ticket", re.I)

_PATTERN_MATCH_THRESHOLD = 0.55

_BB_POSTING_KEYS = (
    "posting_account",
    "bb_posting_account",
    "ledger_account",
    "booking_account",
    "konto",
    "soll_konto",
    "haben_konto",
    "account_number",
)


def extract_bb_posting_account(bb_payload: dict | None) -> str | None:
    """Posting account number from BB/CSV raw payload (not own bank account)."""
    if not isinstance(bb_payload, dict):
        return None
    for key in _BB_POSTING_KEYS:
        raw = str(bb_payload.get(key) or "").strip()
        if raw and re.fullmatch(r"\d{3,5}", raw):
            return raw
    return None


def entity_kinds_for_posting_account(db: Session, account_number: str | None) -> list[str]:
    row = find_posting_account_by_number(db, account_number)
    if not row or not row.entity_kinds:
        return []
    return [str(k).strip().lower() for k in row.entity_kinds if str(k).strip()]


def infer_entity_kind_from_posting_account(db: Session, account_number: str | None) -> str | None:
    kinds = entity_kinds_for_posting_account(db, account_number)
    if len(kinds) == 1:
        return kinds[0]
    return None


def _direction_bucket(direction: str | None) -> str | None:
    d = str(direction or "").strip().lower()
    if d in {"outbound", "outgoing", "ausgang", "debit"}:
        return "outgoing"
    if d in {"inbound", "incoming", "eingang", "credit"}:
        return "incoming"
    return None


def list_active_posting_accounts(db: Session) -> list[PaymentPostingAccount]:
    return list(
        db.execute(
            select(PaymentPostingAccount)
            .where(
                PaymentPostingAccount.deleted_at.is_(None),
                PaymentPostingAccount.is_active.is_(True),
            )
            .order_by(PaymentPostingAccount.priority.desc(), PaymentPostingAccount.account_number.asc())
        ).scalars().all()
    )


def find_posting_account_by_number(db: Session, account_number: str | None) -> PaymentPostingAccount | None:
    acct = str(account_number or "").strip()
    if not acct:
        return None
    return db.execute(
        select(PaymentPostingAccount).where(
            PaymentPostingAccount.deleted_at.is_(None),
            PaymentPostingAccount.is_active.is_(True),
            PaymentPostingAccount.account_number == acct,
        )
    ).scalar_one_or_none()


def _account_fits_context(
    account: PaymentPostingAccount,
    *,
    dir_bucket: str | None,
    entity_kind: str | None,
) -> bool:
    direction = str(account.direction or "both").strip().lower()
    if dir_bucket and direction not in {"both", dir_bucket}:
        return False
    kinds = account.entity_kinds or []
    kind = str(entity_kind or "").strip().lower()
    if kinds and kind and kind not in [str(k).lower() for k in kinds]:
        return False
    return True


def _invoice_posting_account(db: Session, invoice_id: Any) -> str | None:
    if not invoice_id:
        return None
    try:
        iid = invoice_id if isinstance(invoice_id, UUID) else UUID(str(invoice_id))
    except (TypeError, ValueError):
        return None
    row = db.get(DocumentInvoice, iid)
    if not row:
        return None
    return str(row.bb_posting_account or "").strip() or None


def _invoice_tax_exchange(db: Session, invoice_id: Any) -> bool | None:
    if not invoice_id:
        return None
    try:
        iid = invoice_id if isinstance(invoice_id, UUID) else UUID(str(invoice_id))
    except (TypeError, ValueError):
        return None
    row = db.get(DocumentInvoice, iid)
    if not row:
        return None
    return bool(row.tax_exchange)


def _invoice_has_positive_vat(db: Session, invoice_id: Any) -> bool:
    if not invoice_id:
        return False
    try:
        iid = invoice_id if isinstance(invoice_id, UUID) else UUID(str(invoice_id))
    except (TypeError, ValueError):
        return False
    row = db.get(DocumentInvoice, iid)
    if not row or row.value_vat_euro is None:
        return False
    try:
        return float(row.value_vat_euro) > 0
    except (TypeError, ValueError):
        return False


def _resolve_incoming_customer_revenue_account(
    db: Session,
    *,
    invoice_id: Any,
    invoice_entity_conflict: bool,
) -> tuple[str, str, float] | None:
    """SKR03 revenue account for inbound customer payments (8337 §13b vs 8400 19%)."""
    if invoice_id and not invoice_entity_conflict:
        tax_exchange = _invoice_tax_exchange(db, invoice_id)
        if tax_exchange is True:
            return "8337", "rule_incoming_customer_13b_invoice", 0.94
        if tax_exchange is False and _invoice_has_positive_vat(db, invoice_id):
            return "8400", "rule_incoming_customer_vat_invoice", 0.94
        if tax_exchange is False:
            return "8400", "rule_incoming_customer_invoice", 0.88
    return "8337", "rule_incoming_customer_13b_default", 0.82


def _build_match_text(
    *,
    purpose: str,
    counterparty: str,
    counterparty_iban: str | None = None,
    account_holder_name: str | None = None,
) -> dict[str, str]:
    purpose_text = str(purpose or "")
    counterparty_text = str(counterparty or "")
    holder_text = str(account_holder_name or "").strip()
    iban_text = normalize_iban(counterparty_iban) or ""
    combined = "\n".join(
        part for part in (purpose_text, counterparty_text, holder_text, iban_text) if part
    ).strip()
    return {
        "purpose": purpose_text,
        "counterparty": counterparty_text,
        "account_holder": holder_text,
        "iban": iban_text,
        "any": combined,
    }


def _score_purpose_patterns(text_parts: dict[str, str], patterns: list | None) -> float:
    if not patterns:
        return 0.0
    score = 0.0
    for entry in patterns:
        if not isinstance(entry, dict):
            continue
        field = str(entry.get("field") or "any").strip().lower()
        pattern = str(entry.get("pattern") or "").strip()
        weight = float(entry.get("weight") or 50) / 100.0
        if not pattern:
            continue
        try:
            rx = re.compile(pattern, re.IGNORECASE)
        except re.error:
            continue
        haystack = text_parts.get(field) or text_parts.get("any") or ""
        if field == "any":
            haystack = text_parts.get("any") or ""
        if rx.search(haystack):
            score += weight
    return score


def _score_posting_account_candidate(
    account: PaymentPostingAccount,
    *,
    text_parts: dict[str, str],
    dir_bucket: str | None,
    entity_kind: str | None,
) -> float:
    if not _account_fits_context(account, dir_bucket=dir_bucket, entity_kind=entity_kind):
        return 0.0
    pattern_score = _score_purpose_patterns(text_parts, account.purpose_patterns)
    if pattern_score <= 0 and account.purpose_patterns:
        return 0.0
    base = float(account.priority or 0) / 1000.0
    if not account.purpose_patterns:
        base += 0.05
    return base + pattern_score


def _best_pattern_match(
    db: Session,
    *,
    text_parts: dict[str, str],
    dir_bucket: str | None,
    entity_kind: str | None,
) -> tuple[PaymentPostingAccount | None, float]:
    best: PaymentPostingAccount | None = None
    best_score = 0.0
    for account in list_active_posting_accounts(db):
        score = _score_posting_account_candidate(
            account,
            text_parts=text_parts,
            dir_bucket=dir_bucket,
            entity_kind=entity_kind,
        )
        if score > best_score:
            best_score = score
            best = account
    if best_score < _PATTERN_MATCH_THRESHOLD:
        return None, 0.0
    return best, best_score


def resolve_posting_account_suggestion(
    db: Session,
    *,
    purpose: str | None,
    counterparty_name: str | None,
    counterparty_iban: str | None = None,
    account_holder_name: str | None = None,
    direction: str | None,
    entity_kind: str | None,
    entity_id: Any,
    invoice_id: Any,
    invoice_entity_conflict: bool,
    manual_override: bool,
    existing_account: str | None,
    bb_payload: dict | None = None,
) -> dict[str, Any]:
    """Suggest bb_posting_account — hard rules first, never overwrite manual override."""
    payload_account = extract_bb_posting_account(bb_payload)
    existing_account = str(existing_account or payload_account or "").strip() or None

    if manual_override and existing_account:
        acct = existing_account
        return {
            "bb_posting_account": acct,
            "bb_posting_account_source": "manual",
            "bb_posting_account_confidence": 1.0,
        }

    purpose_text = str(purpose or "")
    counterparty = str(counterparty_name or "")
    dir_bucket = _direction_bucket(direction)
    kind = str(entity_kind or "").strip().lower()
    text_parts = _build_match_text(
        purpose=purpose_text,
        counterparty=counterparty,
        counterparty_iban=counterparty_iban,
        account_holder_name=account_holder_name,
    )
    has_rg_nr = bool(_RG_NR_PATTERN.search(purpose_text))
    mopla_travel = bool(_MOPLA_TRAVEL_PATTERN.search(text_parts.get("any") or ""))

    # Known account number from payment/BB record — validate against reference table
    known = find_posting_account_by_number(db, existing_account)
    if known:
        if _account_fits_context(known, dir_bucket=dir_bucket, entity_kind=kind):
            return {
                "bb_posting_account": known.account_number,
                "bb_posting_account_source": "account_reference",
                "bb_posting_account_confidence": 0.88,
            }
        if _account_fits_context(known, dir_bucket=None, entity_kind=kind):
            return {
                "bb_posting_account": known.account_number,
                "bb_posting_account_source": "account_reference",
                "bb_posting_account_confidence": 0.86,
            }
        inferred_kind = infer_entity_kind_from_posting_account(db, known.account_number)
        if inferred_kind and (not kind or kind == inferred_kind):
            return {
                "bb_posting_account": known.account_number,
                "bb_posting_account_source": "account_reference",
                "bb_posting_account_confidence": 0.85,
            }

    # Linked invoice already has Buchungskonto
    invoice_account = _invoice_posting_account(db, invoice_id)
    if invoice_account and not invoice_entity_conflict:
        if find_posting_account_by_number(db, invoice_account) or invoice_account:
            return {
                "bb_posting_account": invoice_account,
                "bb_posting_account_source": "invoice",
                "bb_posting_account_confidence": 0.93,
            }

    # Hard rule: Privatentnahme → 1800 (Mandant / Inhaber)
    if dir_bucket == "outgoing" and _PRIVATENTNAHME_PATTERN.search(purpose_text):
        if (
            _KAI_BISCHOFF_PATTERN.search(counterparty)
            or _KAI_BISCHOFF_PATTERN.search(purpose_text)
            or kind in {"mandant", "other_contact"}
        ):
            return {
                "bb_posting_account": "1800",
                "bb_posting_account_source": "rule_privatentnahme",
                "bb_posting_account_confidence": 0.98,
            }

    # Hard rule: ATM Barauszahlung (Fremdbank-Automat, ohne Gegenkonto-IBAN) → 1800
    if dir_bucket == "outgoing" and is_atm_cash_withdrawal(
        counterparty_name=counterparty,
        counterparty_iban=counterparty_iban,
        purpose=purpose_text,
        direction=direction,
        bb_payload=bb_payload,
    ):
        return {
            "bb_posting_account": "1800",
            "bb_posting_account_source": "rule_atm_privatentnahme",
            "bb_posting_account_confidence": 0.97,
        }

    # Hard rule: Privateinlage → 1890 (Inhaber → Geschäftskonto)
    if dir_bucket == "incoming" and _PRIVATEINLAGE_PATTERN.search(purpose_text):
        if (
            _KAI_BISCHOFF_PATTERN.search(counterparty)
            or _KAI_BISCHOFF_PATTERN.search(purpose_text)
            or kind in {"mandant", "other_contact"}
        ):
            return {
                "bb_posting_account": "1890",
                "bb_posting_account_source": "rule_privateinlage",
                "bb_posting_account_confidence": 0.98,
            }

    # MoPla / Reisekosten pattern before generic sub rule (4673 vs 3123)
    if mopla_travel and (dir_bucket == "outgoing" or dir_bucket is None):
        pattern_account, pattern_score = _best_pattern_match(
            db,
            text_parts=text_parts,
            dir_bucket=dir_bucket,
            entity_kind=kind or "lieferant",
        )
        if pattern_account and pattern_account.account_number == "4673" and pattern_score >= _PATTERN_MATCH_THRESHOLD:
            return {
                "bb_posting_account": "4673",
                "bb_posting_account_source": "rule_purpose_pattern",
                "bb_posting_account_confidence": min(0.97, 0.6 + pattern_score * 0.35),
            }

    # Hard rule: Subunternehmer-Ausgang → 3123 (entity match reicht)
    if kind == "subunternehmer" and entity_id and (dir_bucket == "outgoing" or dir_bucket is None):
        confidence = 0.92 if dir_bucket == "outgoing" else 0.88
        source = "rule_subunternehmer"
        if invoice_id and not invoice_entity_conflict:
            confidence = 0.96 if has_rg_nr else 0.94
            source = "rule_sub_invoice" if has_rg_nr else "rule_sub_entity"
        return {
            "bb_posting_account": "3123",
            "bb_posting_account_source": source,
            "bb_posting_account_confidence": confidence,
        }

    # DB-driven: Verwendungszweck / Gegenkonto (Finanzamt USt, EST, Erstattung, …)
    pattern_account, pattern_score = _best_pattern_match(
        db,
        text_parts=text_parts,
        dir_bucket=dir_bucket,
        entity_kind=kind,
    )
    if pattern_account:
        confidence = min(0.97, 0.6 + pattern_score * 0.35)
        if kind == "finanzamt" and entity_id:
            confidence = min(0.98, confidence + 0.05)
        if _FINANZAMT_COUNTERPARTY_PATTERN.search(counterparty) and not kind:
            confidence = min(0.96, confidence + 0.03)
        return {
            "bb_posting_account": pattern_account.account_number,
            "bb_posting_account_source": "rule_purpose_pattern",
            "bb_posting_account_confidence": round(confidence, 3),
        }

    # Hard rule: inbound customer revenue — §13b (8337) default, 8400 only with VAT invoice
    if dir_bucket == "incoming" and kind == "kunde" and entity_id:
        revenue = _resolve_incoming_customer_revenue_account(
            db,
            invoice_id=invoice_id,
            invoice_entity_conflict=invoice_entity_conflict,
        )
        if revenue:
            account_number, source, confidence = revenue
            return {
                "bb_posting_account": account_number,
                "bb_posting_account_source": source,
                "bb_posting_account_confidence": confidence,
            }

    return {
        "bb_posting_account": str(existing_account or "").strip() or None,
        "bb_posting_account_source": None,
        "bb_posting_account_confidence": None,
    }


def sync_stage_item_posting_account(db: Session, item) -> str | None:
    """Persist suggested Buchungskonto on stage item — same repair path as bank link."""
    from app.services.payment_stage_matching_contract import read_entscheidung, write_entscheidung

    entscheidung = read_entscheidung(item)
    if entscheidung.get("manual_posting_override") and str(item.bb_posting_account or "").strip():
        return str(item.bb_posting_account).strip()

    direction = str(getattr(item, "direction", "") or "").strip()
    if not direction and isinstance(getattr(item, "bb_payload", None), dict):
        direction = str(item.bb_payload.get("direction") or "").strip()

    patch = resolve_posting_account_suggestion(
        db,
        purpose=getattr(item, "purpose", None),
        counterparty_name=getattr(item, "counterparty_name", None),
        counterparty_iban=getattr(item, "counterparty_iban", None),
        account_holder_name=getattr(item, "account_holder_name", None),
        direction=direction or None,
        entity_kind=getattr(item, "entity_kind", None),
        entity_id=getattr(item, "entity_id", None),
        invoice_id=getattr(item, "invoice_id", None),
        invoice_entity_conflict=bool(entscheidung.get("invoice_entity_conflict")),
        manual_override=False,
        existing_account=str(item.bb_posting_account or entscheidung.get("bb_posting_account") or "").strip() or None,
        bb_payload=getattr(item, "bb_payload", None),
    )
    acct = str(patch.get("bb_posting_account") or "").strip() or None
    if not acct:
        return None
    if acct != str(item.bb_posting_account or "").strip():
        item.bb_posting_account = acct
        prev_manual = bool(entscheidung.get("manual_posting_override"))
        write_entscheidung(
            item,
            {
                "bb_posting_account": acct,
                "bb_posting_account_source": patch.get("bb_posting_account_source"),
                "bb_posting_account_confidence": patch.get("bb_posting_account_confidence"),
                "manual_posting_override": prev_manual,
            },
        )
    return acct
