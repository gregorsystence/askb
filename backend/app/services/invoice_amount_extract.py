"""Invoice amount candidate extraction with date exclusion and EUR integer support."""
from __future__ import annotations

import re
import time
from decimal import Decimal
from typing import Any, Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_value_buzzword import DocumentValueBuzzword
from app.services.money_parse import parse_money_decimal

_DECIMAL_AMOUNT_PATTERN = re.compile(
    r"(?<!\d)(\d{1,3}(?:[.\s']\d{3})*[.,]\d{2}|\d+[.,]\d{2})(?!\d)"
)
_EUR_INTEGER_PATTERN = re.compile(
    r"(?<!\d)(\d{1,3}(?:[.\s']\d{3})+|\d{3,})(?=\s*(?:€|EUR|eur|euro)\b)"
)
_FULL_DATE_PATTERN = re.compile(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b")
_DATE_KEYWORDS = (
    "datum",
    "date",
    "rechnungsdatum",
    "invoice date",
    "data wystawienia",
    "termin",
    "due date",
)

KEYWORD_TOTAL = (
    "brutto",
    "gesamt",
    "summe",
    "zu zahlen",
    "zahlbetrag",
    "amount due",
    "total due",
    "grand total",
    "kwota do zaplaty",
    "do zaplaty",
    "naleznosc",
    "wartosc brutto",
)
KEYWORD_NET_DEFAULT = (
    "netto",
    "net amount",
    "subtotal",
    "gebühren",
    "gebuehren",
    "charges",
    "fees",
)
KEYWORD_NON_TOTAL = ("netto", "vat", "mwst", "tax", "podatek", "gebühren", "gebuehren", "charges", "fees")

_BUZZWORD_CACHE_TTL_SECONDS = 300
_AMOUNT_BUZZWORD_CACHE: dict[str, Any] = {"loaded_at": 0.0, "net_keywords": (), "net_regexes": []}


def _load_net_amount_buzzwords(db: Session | None = None) -> tuple[tuple[str, ...], list[re.Pattern[str]]]:
    now = time.time()
    loaded_at = float(_AMOUNT_BUZZWORD_CACHE.get("loaded_at") or 0.0)
    if (now - loaded_at) <= _BUZZWORD_CACHE_TTL_SECONDS and _AMOUNT_BUZZWORD_CACHE.get("net_keywords"):
        return (
            tuple(_AMOUNT_BUZZWORD_CACHE.get("net_keywords") or KEYWORD_NET_DEFAULT),
            list(_AMOUNT_BUZZWORD_CACHE.get("net_regexes") or []),
        )

    keywords: list[str] = list(KEYWORD_NET_DEFAULT)
    regexes: list[re.Pattern[str]] = []
    if db is not None:
        try:
            rows = db.execute(
                select(DocumentValueBuzzword)
                .where(
                    DocumentValueBuzzword.deleted_at.is_(None),
                    DocumentValueBuzzword.field_key == "value_net_euro",
                    DocumentValueBuzzword.is_active.is_(True),
                )
                .order_by(DocumentValueBuzzword.priority.desc(), DocumentValueBuzzword.created_at.asc())
            ).scalars().all()
            for row in rows:
                pattern = str(row.pattern or "").strip()
                if not pattern:
                    continue
                if bool(row.is_regex):
                    try:
                        regexes.append(re.compile(pattern, flags=re.I))
                    except re.error:
                        continue
                else:
                    keywords.append(pattern.lower())
        except Exception:
            pass

    deduped_keywords: list[str] = []
    seen: set[str] = set()
    for keyword in keywords:
        low = str(keyword or "").strip().lower()
        if not low or low in seen:
            continue
        seen.add(low)
        deduped_keywords.append(low)

    _AMOUNT_BUZZWORD_CACHE["loaded_at"] = now
    _AMOUNT_BUZZWORD_CACHE["net_keywords"] = tuple(deduped_keywords)
    _AMOUNT_BUZZWORD_CACHE["net_regexes"] = regexes
    return tuple(deduped_keywords), regexes


def _extract_net_from_buzzword_regexes(blob: str, regexes: list[re.Pattern[str]]) -> Decimal | None:
    for pattern in regexes:
        match = pattern.search(blob)
        if not match:
            continue
        raw = match.group(1) if match.groups() else match.group(0)
        dec = parse_money_decimal(raw)
        if dec is not None:
            return dec
    return None


def _currency_hint_from_context(ctx: str) -> str | None:
    low = str(ctx or "").lower()
    if re.search(r"(€|\beur\b)", low):
        return "eur"
    if re.search(r"(\bpln\b|zł|\bzl\b)", low):
        return "pln"
    return None


def _currency_hint_around_amount(blob: str, start: int, end: int) -> str | None:
    window_start = max(0, start - 12)
    window_end = min(len(blob), end + 12)
    window = blob[window_start:window_end].lower()
    hits: list[tuple[int, str]] = []
    for match in re.finditer(r"(€|\beur\b|\bpln\b|zł|\bzl\b)", window):
        token = match.group(0)
        absolute_start = window_start + match.start()
        distance = min(abs(absolute_start - start), abs(absolute_start - end))
        if token in {"€", "eur"}:
            hits.append((distance, "eur"))
        else:
            hits.append((distance, "pln"))
    if not hits:
        return None
    hits.sort(key=lambda row: row[0])
    return hits[0][1]


def is_amount_match_excluded(blob: str, match: re.Match[str], *, dec: Decimal) -> bool:
    start, end = match.start(), match.end()
    after = blob[end : min(len(blob), end + 8)]
    if re.match(r"\.\d{2,4}\b", after):
        return True
    window_start = max(0, start - 4)
    window_end = min(len(blob), end + 12)
    if _FULL_DATE_PATTERN.search(blob[window_start:window_end]):
        return True
    ctx = blob[max(0, start - 30) : min(len(blob), end + 30)].lower()
    currency_hint = _currency_hint_around_amount(blob, start, end) or _currency_hint_from_context(ctx)
    if dec < Decimal("100") and currency_hint != "eur" and any(k in ctx for k in _DATE_KEYWORDS):
        return True
    if dec < Decimal("100") and not currency_hint and not any(k in ctx for k in KEYWORD_TOTAL):
        if re.search(r"\d{1,2}[./-]\d{1,2}", ctx):
            return True
    return False


def iter_invoice_amount_candidates(blob: str) -> Iterator[tuple[Decimal, str, int, int, str | None]]:
    seen: set[tuple[str, int]] = set()
    for pattern in (_DECIMAL_AMOUNT_PATTERN, _EUR_INTEGER_PATTERN):
        for m in pattern.finditer(blob):
            raw = m.group(1)
            dec = parse_money_decimal(raw)
            if dec is None:
                continue
            key = (raw, m.start())
            if key in seen:
                continue
            if is_amount_match_excluded(blob, m, dec=dec):
                continue
            seen.add(key)
            ctx = blob[max(0, m.start() - 45) : min(len(blob), m.end() + 45)].lower()
            hint = _currency_hint_around_amount(blob, m.start(), m.end()) or _currency_hint_from_context(ctx)
            yield dec, raw, m.start(), m.end(), hint


def score_invoice_amount_candidate(
    *,
    dec: Decimal,
    blob: str,
    start: int,
    end: int,
    currency_hint: str | None,
    require_currency: str | None = None,
    net_keywords: tuple[str, ...] = KEYWORD_NET_DEFAULT,
) -> int | None:
    if require_currency and currency_hint != require_currency:
        return None
    ctx = blob[max(0, start - 45) : min(len(blob), end + 45)].lower()
    score = 0
    if currency_hint == "eur":
        score += 80
    elif currency_hint == "pln":
        score += 80 if require_currency == "pln" else -50
    if any(k in ctx for k in KEYWORD_TOTAL):
        score += 50
    if any(k in ctx for k in net_keywords):
        score += 35
    if any(k in ctx for k in KEYWORD_NON_TOTAL):
        score -= 15
    score += int(min(dec, Decimal("1000000")) / Decimal("1000"))
    return score


def extract_best_invoice_amount(text: str | None, *, db: Session | None = None) -> str | None:
    blob = str(text or "").strip()
    if not blob:
        return None
    net_keywords, _regexes = _load_net_amount_buzzwords(db)
    candidates: list[tuple[int, Decimal]] = []
    for dec, _raw, start, end, hint in iter_invoice_amount_candidates(blob):
        score = score_invoice_amount_candidate(
            dec=dec,
            blob=blob,
            start=start,
            end=end,
            currency_hint=hint,
            net_keywords=net_keywords,
        )
        if score is None:
            continue
        candidates.append((score, dec))
    if not candidates:
        return None
    candidates.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return f"{candidates[0][1].quantize(Decimal('0.01'))}"


def extract_total_for_currency(text: str | None, currency: str, *, db: Session | None = None) -> str | None:
    blob = str(text or "").strip()
    if not blob:
        return None
    cur = str(currency or "").strip().lower()
    net_keywords, _regexes = _load_net_amount_buzzwords(db)
    best: tuple[int, Decimal] | None = None
    for dec, _raw, start, end, hint in iter_invoice_amount_candidates(blob):
        score = score_invoice_amount_candidate(
            dec=dec,
            blob=blob,
            start=start,
            end=end,
            currency_hint=hint,
            require_currency=cur,
            net_keywords=net_keywords,
        )
        if score is None:
            continue
        if best is None or (score, dec) > best:
            best = (score, dec)
    if best is None:
        return None
    return f"{best[1].quantize(Decimal('0.01'))}"


def extract_invoice_amount_breakdown(text: str | None, *, preferred_currency: str | None = None, db: Session | None = None) -> dict[str, Any]:
    blob = str(text or "").strip()
    if not blob:
        return {"gross": None, "net": None, "vat": None, "tax_exchange": True}

    preferred = str(preferred_currency or "").strip().lower() or None
    net_keywords, net_regexes = _load_net_amount_buzzwords(db)

    rows: list[tuple[Decimal, str | None, int]] = []
    for dec, _raw, start, _end, hint in iter_invoice_amount_candidates(blob):
        rows.append((dec, hint, start))

    gross: Decimal | None = None
    net: Decimal | None = _extract_net_from_buzzword_regexes(blob, net_regexes)
    vat: Decimal | None = None
    vat_percent: Decimal | None = None
    has_reverse_charge = bool(re.search(r"reverse\s*charge|steuerschuldnerschaft|odwrotne\s+obci", blob, flags=re.I))

    for val, currency_hint, start in rows:
        if preferred == "pln" and currency_hint == "eur":
            continue
        if preferred != "pln" and currency_hint == "pln":
            continue
        label_ctx = blob[max(0, start - 45) : start].lower()
        if gross is None and any(k in label_ctx for k in KEYWORD_TOTAL):
            gross = val
        if net is None and any(k in label_ctx for k in net_keywords):
            net = val
        if vat is None and any(k in label_ctx for k in ("mwst", "ust", "vat", "podatek")) and not re.search(
            r"reverse\s*charge|steuerschuldnerschaft", label_ctx, flags=re.I
        ):
            vat = val
        if vat_percent is None and any(k in label_ctx for k in ("mwst", "ust", "vat", "podatek")):
            pct_match = re.search(r"(\d{1,2}(?:[.,]\d{1,2})?)\s*%", label_ctx)
            if pct_match:
                vat_percent = parse_money_decimal(pct_match.group(1))

    if gross is None:
        if preferred == "pln":
            gross_raw = extract_total_for_currency(blob, "pln", db=db)
        else:
            gross_raw = extract_best_invoice_amount(blob, db=db)
        gross = parse_money_decimal(gross_raw) if gross_raw else None

    if vat is None and gross is not None and net is not None:
        diff = gross - net
        if diff >= Decimal("0"):
            vat = diff.quantize(Decimal("0.01"))

    if net is None and gross is not None:
        net = gross.quantize(Decimal("0.01"))
        vat = Decimal("0.00")

    if has_reverse_charge and gross is not None:
        if net is None:
            net = gross.quantize(Decimal("0.01"))
        vat = Decimal("0.00")
        vat_percent = Decimal("0.00")

    tax_exchange = (vat is None) or (vat == Decimal("0"))
    return {
        "gross": f"{gross.quantize(Decimal('0.01'))}" if gross is not None else None,
        "net": f"{net.quantize(Decimal('0.01'))}" if net is not None else None,
        "vat": f"{vat.quantize(Decimal('0.01'))}" if vat is not None else None,
        "vat_percent": f"{vat_percent.quantize(Decimal('0.01'))}" if vat_percent is not None else None,
        "tax_exchange": tax_exchange,
    }
