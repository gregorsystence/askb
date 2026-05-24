"""Bank statement document type Bool/Heuristik matcher."""
from __future__ import annotations

import re
from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.banking_account import BankingAccount
from app.models.mandant import Mandant
from app.services.matchers.types import Decision, InputContext

_STATEMENT_LABELS = (
    "kontoauszug",
    "kontoauszüge",
    "kontoauszuege",
    "bank statement",
    "account statement",
    "kontoumsätze",
    "kontoumsaetze",
)
_IBAN_PATTERN = re.compile(
    r"\b([A-Z]{2}\s?[0-9]{2}(?:\s?[A-Z0-9]){11,30})\b",
    re.IGNORECASE,
)
_PERIOD_RANGE_PATTERN = re.compile(
    r"\b(\d{2})[./-](\d{2})[./-](\d{4})\s*(?:[-–bis]+)\s*(\d{2})[./-](\d{2})[./-](\d{4})\b",
    re.IGNORECASE,
)
_SINGLE_DATE_PATTERN = re.compile(r"\b(\d{2})[./-](\d{2})[./-](\d{4})\b")
_TRANSACTION_KEYWORDS = ("soll", "haben", "saldo", "umsatz", "buchung", "transaktion")
_INVOICE_GUARD_PATTERN = re.compile(
    r"\b(?:rechnungsnummer|rechnung\s*nr|invoice\s*no|netto|brutto|mwst)\b",
    re.IGNORECASE,
)
_BANK_NAME_FALLBACK = (
    "sparkasse",
    "volksbank",
    "deutsche bank",
    "commerzbank",
    "santander",
    "ing-diba",
    "postbank",
    "hypovereinsbank",
    "dkb",
)


def _has_text(ctx: InputContext) -> bool:
    body = (ctx.text_german or ctx.text_original or "").strip()
    return len(body) > 0


def _label_in_text(text: str, labels: tuple[str, ...]) -> str | None:
    lower = text.lower()
    for label in labels:
        if label in lower:
            return label
    return None


def _parse_date(day: str, month: str, year: str) -> date | None:
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def _extract_period(text: str) -> tuple[date | None, date | None]:
    match = _PERIOD_RANGE_PATTERN.search(text)
    if match:
        start = _parse_date(match.group(1), match.group(2), match.group(3))
        end = _parse_date(match.group(4), match.group(5), match.group(6))
        return start, end
    dates = [_parse_date(m.group(1), m.group(2), m.group(3)) for m in _SINGLE_DATE_PATTERN.finditer(text)]
    dates = [d for d in dates if d is not None]
    if len(dates) >= 2:
        return min(dates), max(dates)
    if len(dates) == 1:
        return dates[0], dates[0]
    return None, None


def _transaction_table_detected(text: str) -> bool:
    lower = text.lower()
    if not any(k in lower for k in _TRANSACTION_KEYWORDS):
        return False
    dates = _SINGLE_DATE_PATTERN.findall(text)
    return len(dates) >= 3


def _bank_name_in_text(text: str) -> str | None:
    lower = text.lower()
    for name in _BANK_NAME_FALLBACK:
        if name in lower:
            return name
    return None


def _normalize_iban(value: str | None) -> str | None:
    raw = re.sub(r"\s+", "", str(value or "").strip().upper())
    return raw or None


def _resolve_mandant_id(ctx: InputContext) -> UUID | None:
    if str(ctx.prematch_entity_kind or "").strip().lower() == "mandant" and ctx.prematch_entity_id:
        try:
            return UUID(str(ctx.prematch_entity_id))
        except ValueError:
            return None
    return None


def _match_bank(
    db: Session,
    *,
    iban: str | None,
    text: str,
    mandant_id: UUID | None,
) -> BankingAccount | None:
    stmt = select(BankingAccount).where(
        BankingAccount.deleted_at.is_(None),
        BankingAccount.is_active.is_(True),
        BankingAccount.owner_kind == "mandant",
    )
    if mandant_id is not None:
        stmt = stmt.where(BankingAccount.owner_id == mandant_id)
    rows = db.execute(stmt).scalars().all()
    if not rows:
        return None
    if iban:
        for row in rows:
            if _normalize_iban(row.iban) == iban:
                return row
    lower = text.lower()
    for row in rows:
        bankname = str(row.bankname or "").strip().lower()
        if bankname and bankname in lower:
            return row
    return rows[0] if len(rows) == 1 else None


def evaluate(ctx: InputContext, *, db: Session | None = None) -> Decision:
    decision = Decision(doc_type_code=ctx.doc_type_code or "bank_statement")
    text = ctx.text_german or ctx.text_original or ""
    has_text = _has_text(ctx)
    decision.add_node(
        name="text_available",
        value=has_text,
        reason_code="text_available_ok" if has_text else "text_missing",
        confidence=1.0 if has_text else 0.0,
    )

    type_hit = _label_in_text(text, _STATEMENT_LABELS)
    decision.add_node(
        name="bank_statement_type_detected",
        value=bool(type_hit),
        reason_code="bank_statement_label_match" if type_hit else "bank_statement_label_missing",
        confidence=0.75 if type_hit else 0.0,
        detail=type_hit,
    )

    transaction_table = _transaction_table_detected(text)
    decision.add_node(
        name="transaction_table_detected",
        value=transaction_table,
        reason_code="transaction_table_match" if transaction_table else "transaction_table_missing",
        confidence=0.7 if transaction_table else 0.0,
    )

    bank_name_hit = _bank_name_in_text(text)
    decision.add_node(
        name="bank_name_detected",
        value=bool(bank_name_hit),
        reason_code="bank_name_match" if bank_name_hit else "bank_name_missing",
        confidence=0.55 if bank_name_hit else 0.0,
        detail=bank_name_hit,
    )

    invoice_guard = bool(_INVOICE_GUARD_PATTERN.search(text))
    decision.add_node(
        name="negative_invoice_guard",
        value=not invoice_guard,
        reason_code="bank_invoice_guard_clear" if not invoice_guard else "bank_invoice_guard_hit",
        confidence=0.0 if invoice_guard else 0.4,
    )

    period_start, period_end = _extract_period(text)
    decision.add_node(
        name="statement_period_detected",
        value=period_start is not None and period_end is not None,
        reason_code="statement_period_match" if period_start else "statement_period_missing",
        confidence=0.65 if period_start else 0.0,
        detail=f"{period_start}:{period_end}" if period_start else None,
    )
    if period_start:
        decision.accepted_fields["period_start"] = period_start.isoformat()
    if period_end:
        decision.accepted_fields["period_end"] = period_end.isoformat()

    iban_match = _IBAN_PATTERN.search(text)
    iban = _normalize_iban(iban_match.group(1) if iban_match else None)
    decision.add_node(
        name="iban_detected",
        value=bool(iban),
        reason_code="iban_pattern_match" if iban else "iban_missing",
        confidence=0.7 if iban else 0.0,
        detail=iban,
    )
    if iban:
        decision.accepted_fields["iban"] = iban

    mandant_id = _resolve_mandant_id(ctx)
    bank_row = _match_bank(db, iban=iban, text=text, mandant_id=mandant_id) if db is not None else None
    decision.add_node(
        name="bank_account_matched",
        value=bank_row is not None,
        reason_code="bank_account_match" if bank_row else "bank_account_missing",
        confidence=0.8 if bank_row else 0.0,
        detail=str(bank_row.id) if bank_row else None,
    )
    if bank_row is not None:
        decision.accepted_fields["bank_id"] = str(bank_row.id)
        decision.accepted_fields["bank_name"] = bank_row.bankname
        decision.accepted_fields["mandant_id"] = str(bank_row.mandant_id)
    elif mandant_id is not None:
        decision.accepted_fields["mandant_id"] = str(mandant_id)

    if not period_start or not period_end:
        decision.required_missing.append("period_start")
    if not iban and bank_row is None:
        decision.required_missing.append("iban")

    return decision


def validate_decision(decision: Decision, *, doc_type_code: str | None = None) -> tuple[Decision, list[str]]:
    from app.services.matchers.heuristic_engine import FieldEngine

    return FieldEngine.validate_decision(decision, doc_type_code=str(doc_type_code or decision.doc_type_code or ""))


__all__ = ["evaluate", "validate_decision"]
