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

# Amount fragment used in labeled patterns (no surrounding lookahead — must
# handle German thousands-only integers like "2.660 €" = 2660 EUR).
#
# Three alternatives in descending specificity:
#   1. Thousands + decimal:  2.660,00  or  26.600,00
#   2. Thousands only:       2.660          ← fixes 2.660→2.66 bug
#   3. Decimal only:         2660,00   or  26,60
#
# !! IMPORTANT: Alt-1 uses `+` (not `*`) for the thousands group so it does NOT
# backtrack into Alt-3 and spuriously match "2.66" from "2.660".
_AMT = r"\d{1,3}(?:[.\s']\d{3})+[.,]\d{2}|\d{1,3}(?:[.\s']\d{3})+|\d+[.,]\d{2}"

_DECIMAL_AMOUNT_PATTERN = re.compile(
    r"(?<!\d)(\d{1,3}(?:[.\s']\d{3})*[.,]\d{2}|\d+[.,]\d{2})(?!\d)"
)
_EUR_INTEGER_PATTERN = re.compile(
    r"(?<!\d)(\d{1,3}(?:[.\s']\d{3})+|\d{3,})(?=[ \t]*(?:€|EUR|eur|euro)\b)"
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

KEYWORD_VAT_DEFAULT = ("mwst", "ust", "vat", "podatek", "umsatzsteuer")
KEYWORD_GROSS_DEFAULT = KEYWORD_TOTAL
KEYWORD_NEGATIVE_OFFSET = (
    "rabatt",
    "guthaben",
    "bisherige",
    "credit",
    "discount",
    "previous",
    "offset",
    "verrechnung",
)

_SUMMARY_BLOCK_HEADER = re.compile(
    r"(?:abrechnungszusammenfassung|billing\s+summary|rechnungszusammenfassung|payment\s+summary|invoice\s+summary)",
    re.I,
)
_LABELED_NET_PATTERN = re.compile(
    r"(?:\*\*)?(?:geb[uü]hren|charges|fees|nettobetrag|net\s+amount)(?:\*\*)?\s*[:#\-]?\s*"
    rf"({_AMT})",
    re.I,
)
_LABELED_VAT_PATTERN = re.compile(
    r"(?:\*\*)?(?:mwst\.?|ust\.?|vat\.?|umsatzsteuer)(?:\*\*)?\s*[:#\-]?\s*"
    rf"({_AMT})",
    re.I,
)
_LABELED_GROSS_PATTERN = re.compile(
    r"(?:\*\*)?(?:summe|gesamtsumme|gesamt|brutto|total|amount\s+due|zu\s+zahlen)(?:\*\*)?\s*[:#\-]?\s*"
    rf"({_AMT})",
    re.I,
)

_DEFAULT_NET_REGEXES: list[re.Pattern[str]] = [
    re.compile(
        rf"\b(?:geb[uü]hren|charges|fees)\s*[:#\-]?\s*({_AMT})",
        re.I,
    ),
]
_DEFAULT_GROSS_REGEXES: list[re.Pattern[str]] = [
    re.compile(
        rf"\bsumme\s*[:#\-]?\s*({_AMT})",
        re.I,
    ),
]
_DEFAULT_VAT_REGEXES: list[re.Pattern[str]] = [
    re.compile(
        rf"\b(?:mwst\.?|ust\.?|vat\.?)\s*[:#\-]?\s*({_AMT})",
        re.I,
    ),
]

_VAT_TRIANGULATION_RATES = (Decimal("19"), Decimal("7"))
_VAT_TRIANGULATION_RATES_PLN = (Decimal("23"), Decimal("8"), Decimal("5"), Decimal("19"), Decimal("7"))
_VAT_AMOUNT_TOLERANCE = Decimal("0.03")

_REVERSE_CHARGE_PATTERN = re.compile(
    r"(§?\s*13\s*b|13b\s*ustg|reverse\s*charge|steuerschuldnerschaft|empfaenger\s+schuldet|recipient\s+liable|odwrotne\s+obci|umgekehrte\s+belastung|reverse-charge)",
    re.I,
)
_PROSE_NETTO_BETRAG_PATTERN = re.compile(
    r"nettobetrag\s+(?:von\s+)?(\d{1,3}(?:[.\s']\d{3})*(?:[.,]\d{2})?|\d+(?:[.,]\d{2})?)\s*(?:€|eur)\b",
    re.I,
)
_ZERO_VAT_NET_INVOICE_PATTERN = re.compile(
    r"(?:brak\s*/?\s*none|\b0\s*,\s*00\s*(?:eur|€))",
    re.I,
)

_PLN_AMOUNT = rf"({_AMT})"

_PLN_EUR_RATIO_MIN = Decimal("2.8")
_PLN_EUR_RATIO_MAX = Decimal("6.5")
_EUR_CURRENCY_RE = re.compile(r"(€|\beur\b|\beuro\b)", re.I)
_PLN_CURRENCY_RE = re.compile(r"(\bpln\b|zł|\bzl\b|zloty|złoty)", re.I)
_CONTRACT_LINE_KEYWORDS = (
    "umowa nr",
    "umowy nr",
    "według umowy",
    "wedlug umowy",
    "vertag nr",
    "vertrag nr",
    "contract nr",
    "rahmenvertrag",
)
_TOTAL_LINE_KEYWORDS = (
    "razem",
    "suma",
    "insgesamt",
    "gesamt",
    "gesamtsumme",
    "endsumme",
    "total",
    "do zaplaty",
    "do zapłaty",
    "zu zahlen",
)
_PLN_MWST_SUMMARY_PATTERN = re.compile(
    rf"mwst\.?\s*(?P<rate>\d{{1,2}})\s*%?\s*{_PLN_AMOUNT}\s*{_PLN_AMOUNT}\s*{_PLN_AMOUNT}",
    re.I | re.S,
)
_PLN_TOTALS_ROW_PATTERN = re.compile(
    rf"(?:insgesamt|gesamtsumme|razem|suma)\s*:?\s*{_PLN_AMOUNT}\s*{_PLN_AMOUNT}\s*{_PLN_AMOUNT}",
    re.I,
)
_PLN_GROSS_ONLY_PATTERN = re.compile(
    rf"gesamtsumme\s*:\s*{_PLN_AMOUNT}\s*pln",
    re.I,
)
_NBP_EXCHANGE_RATE_PATTERN = re.compile(
    r"\beuro\b\s+\d{1,2}[.,]\d+\s+\d+/a/nbp/",
    re.I,
)
_EXPLICIT_EUR_AMOUNT_FOOTER_PATTERN = re.compile(
    r"(?<!\d)(\d{1,3}(?:[.\s']\d{3})*(?:[.,]\d{2})?|\d+)\s+euro\b",
    re.I,
)

_AMOUNT_TOKEN = rf"({_AMT})"
# Correction invoice totals: allow optional leading minus (KORREKTURFAKTURA / FAKTURA KORYGUJĄCA).
# Wrap _AMT in a non-capturing group so -? applies to all its alternatives.
_CORR_SIGNED = rf"(-?(?:{_AMT}))"
_CORRECTION_INVOICE_GROSS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(rf"gesamt\s+korrektur\s+eur\s+{_CORR_SIGNED}", re.I),            # DE: GESAMT KORREKTUR EUR -532,00
    re.compile(rf"razem\s+korekty\s+eur\s+{_CORR_SIGNED}", re.I),               # PL: RAZEM KOREKTY EUR -532,00
    re.compile(rf"razem\s+korekty\s*:?\s*{_CORR_SIGNED}\s*(?:€|eur)\b", re.I),  # PL inline: RAZEM KOREKTY: -532,00 EUR
)
_CORRECTION_INVOICE_MARKERS = re.compile(
    r"korrekturfaktura|faktura\s+koryguj[aą]ca|razem\s+korekty|gesamt\s+korrektur",
    re.I,
)
_EUR_LABELED_TOTAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        rf"(?:do\s+zap[lł]aty|do\s+zaplaty|razem|suma|f[aä]lliger\s+betrag)\s*:?\s*{_AMOUNT_TOKEN}\s*(?:€|eur)\b",
        re.I,
    ),
    re.compile(
        rf"razem\s+eur\s*{_AMOUNT_TOKEN}",
        re.I,
    ),
    re.compile(
        rf"(?:€|eur)\s*{_AMOUNT_TOKEN}\s*(?:do\s+zap[lł]aty|razem)\b",
        re.I,
    ),
)
_DE_POSITIONEN_NETTO_PATTERN = re.compile(
    rf"positionen\s+netto\s*[:.]?\s*{_AMOUNT_TOKEN}\s*(?:€|eur)?",
    re.I,
)
_DE_ENDSUMME_PATTERN = re.compile(
    rf"(?:endsumme|gesamtbetrag|rechnungsbetrag|zu\s+zahlen)\s*[:.]?\s*{_AMOUNT_TOKEN}\s*(?:€|eur)?",
    re.I,
)
_DE_NETTO_MWST_GESAMT_HEADER_PATTERN = re.compile(
    r"summe\s+netto\s+mwst\.?\s+gesamtbetrag",
    re.I | re.S,
)
_DE_NETTO_MWST_GESAMT_ROW_PATTERN = re.compile(
    rf"{_AMOUNT_TOKEN}\s*(?:€|eur)?\s+{_AMOUNT_TOKEN}\s*(?:€|eur)?\s+{_AMOUNT_TOKEN}\s*(?:€|eur)?",
    re.I,
)
_DE_MWST_PROSE_ON_NET_PATTERN = re.compile(
    rf"(?P<vat>{_AMOUNT_TOKEN})\s*(?:€|eur)?\s*mwst\.?\s*zu\s*(?P<rate>\d{{1,2}}(?:[.,]\d{{1,2}})?)\s*%\s*"
    rf"(?:auf\s+)?(?:€|eur)?\s*(?P<net>{_AMOUNT_TOKEN})\s*(?:€|eur)?\s*netto",
    re.I,
)
_DE_UST_LINE_PATTERN = re.compile(
    rf"positionen\s+ust\.?\s*(?P<rate>\d{{1,2}}(?:[.,]\d{{1,2}})?)\s*%\s*"
    rf"(?:auf\s+{_AMOUNT_TOKEN}\s*(?:€|eur)?\s*)?(?P<vat>{_AMOUNT_TOKEN})\s*(?:€|eur)?",
    re.I,
)
_DE_UST_ALT_PATTERN = re.compile(
    rf"(?:mwst|ust|vat)\.?\s*(?P<rate>\d{{1,2}}(?:[.,]\d{{1,2}})?)\s*%\s*"
    rf"(?:auf|von|from)\s+{_AMOUNT_TOKEN}\s*(?:€|eur)?\s*[:.]?\s*(?P<vat>{_AMOUNT_TOKEN})\s*(?:€|eur)?",
    re.I,
)
_WEIGHT_CONTEXT_TOKENS = (
    "nettogewicht",
    "bruttogewicht",
    "positions-nettogewicht",
    "positions-bruttogewicht",
    "gewicht",
    " weight",
    " kg",
    "kilogramm",
)

_BUZZWORD_CACHE_TTL_SECONDS = 300
_AMOUNT_BUZZWORD_CACHE: dict[str, Any] = {
    "loaded_at": 0.0,
    "net_keywords": (),
    "net_regexes": [],
    "gross_keywords": (),
    "gross_regexes": [],
    "vat_keywords": (),
    "vat_regexes": [],
}


def _load_amount_buzzwords_for_field(
    db: Session | None,
    field_key: str,
    default_keywords: tuple[str, ...],
) -> tuple[tuple[str, ...], list[re.Pattern[str]]]:
    keywords: list[str] = list(default_keywords)
    regexes: list[re.Pattern[str]] = []
    if db is not None:
        try:
            rows = db.execute(
                select(DocumentValueBuzzword)
                .where(
                    DocumentValueBuzzword.deleted_at.is_(None),
                    DocumentValueBuzzword.field_key == field_key,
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
    deduped: list[str] = []
    seen: set[str] = set()
    for keyword in keywords:
        low = str(keyword or "").strip().lower()
        if not low or low in seen:
            continue
        seen.add(low)
        deduped.append(low)
    return tuple(deduped), regexes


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
    _AMOUNT_BUZZWORD_CACHE["net_regexes"] = _DEFAULT_NET_REGEXES + regexes
    gross_keywords, gross_regexes = _load_amount_buzzwords_for_field(db, "value_gross_euro", KEYWORD_GROSS_DEFAULT)
    vat_keywords, vat_regexes = _load_amount_buzzwords_for_field(db, "value_vat_euro", KEYWORD_VAT_DEFAULT)
    _AMOUNT_BUZZWORD_CACHE["gross_keywords"] = gross_keywords
    _AMOUNT_BUZZWORD_CACHE["gross_regexes"] = _DEFAULT_GROSS_REGEXES + gross_regexes
    _AMOUNT_BUZZWORD_CACHE["vat_keywords"] = vat_keywords
    _AMOUNT_BUZZWORD_CACHE["vat_regexes"] = _DEFAULT_VAT_REGEXES + vat_regexes
    return tuple(deduped_keywords), _AMOUNT_BUZZWORD_CACHE["net_regexes"]


def _load_gross_amount_buzzwords(db: Session | None = None) -> tuple[str, ...]:
    _load_net_amount_buzzwords(db)
    return tuple(_AMOUNT_BUZZWORD_CACHE.get("gross_keywords") or KEYWORD_GROSS_DEFAULT)


def _load_vat_amount_buzzwords(db: Session | None = None) -> tuple[str, ...]:
    _load_net_amount_buzzwords(db)
    return tuple(_AMOUNT_BUZZWORD_CACHE.get("vat_keywords") or KEYWORD_VAT_DEFAULT)


def _load_gross_amount_regexes(db: Session | None = None) -> list[re.Pattern[str]]:
    _load_net_amount_buzzwords(db)
    return list(_AMOUNT_BUZZWORD_CACHE.get("gross_regexes") or _DEFAULT_GROSS_REGEXES)


def _load_vat_amount_regexes(db: Session | None = None) -> list[re.Pattern[str]]:
    _load_net_amount_buzzwords(db)
    return list(_AMOUNT_BUZZWORD_CACHE.get("vat_regexes") or _DEFAULT_VAT_REGEXES)


def _has_eur_currency_marker(text: str | None) -> bool:
    return bool(_EUR_CURRENCY_RE.search(str(text or "")))


def _has_pln_currency_marker(text: str | None) -> bool:
    return bool(_PLN_CURRENCY_RE.search(str(text or "")))


def _dual_currency_table_headers(blob: str) -> bool:
    low = str(blob or "").lower()
    if not low:
        return False
    euro_col = bool(
        re.search(r"(warto[śs][ćc]|cena|cena jedn\.?\s*netto|nettobetrag|bruttobetrag).{0,40}\beuro\b", low)
        or re.search(r"\beuro\b.{0,20}\bpln\b", low)
    )
    pln_col = bool(re.search(r"(warto[śs][ćc]|cena|cena jedn\.?\s*netto|nettobetrag|bruttobetrag).{0,40}\bpln\b", low))
    if euro_col and pln_col:
        return True
    return _has_eur_currency_marker(low) and _has_pln_currency_marker(low)


def text_has_both_eur_and_pln(text: str | None) -> bool:
    blob = str(text or "").strip()
    if not blob:
        return False
    return _has_pln_currency_marker(blob) and _has_eur_currency_marker(blob)


def _has_plausible_implicit_eur_pln_pairs(blob: str) -> bool:
    for line in str(blob or "").splitlines():
        amounts = _line_decimal_amounts(line)
        if len(amounts) >= 2 and _is_plausible_pln_eur_pair(amounts[-2], amounts[-1]):
            return True
        if len(amounts) >= 3 and _amounts_close(amounts[-3], amounts[-2]) and _is_plausible_pln_eur_pair(
            amounts[-2], amounts[-1]
        ):
            return True
    return False


def _text_has_implicit_dual_currency(blob: str) -> bool:
    """GOFIN/pixel forms: PLN column missing from text but EUR+PLN amounts appear with NBP rate."""
    text = str(blob or "").strip()
    if not text or not _has_eur_currency_marker(text):
        return False
    if not _has_plausible_implicit_eur_pln_pairs(text):
        return False
    low = text.lower()
    if _NBP_EXCHANGE_RATE_PATTERN.search(low):
        return True
    if _EXPLICIT_EUR_AMOUNT_FOOTER_PATTERN.search(text):
        return True
    if any(k in low for k in _CONTRACT_LINE_KEYWORDS) and ("gofin" in low or "druki" in low):
        return True
    return False


def text_has_dual_currency_layout(text: str | None) -> bool:
    blob = str(text or "").strip()
    if not blob:
        return False
    return (
        text_has_both_eur_and_pln(blob)
        or _dual_currency_table_headers(blob)
        or _text_has_implicit_dual_currency(blob)
    )


def text_has_pln_without_eur(text: str | None) -> bool:
    blob = str(text or "").strip()
    if not blob:
        return False
    return _has_pln_currency_marker(blob) and not _has_eur_currency_marker(blob)


def _is_plausible_pln_eur_pair(eur: Decimal, pln: Decimal) -> bool:
    if eur <= Decimal("0") or pln <= eur:
        return False
    ratio = pln / eur
    return _PLN_EUR_RATIO_MIN <= ratio <= _PLN_EUR_RATIO_MAX


def _amounts_close(a: Decimal, b: Decimal, *, tolerance: Decimal = Decimal("0.05")) -> bool:
    return abs(a - b) <= tolerance


def _dual_currency_line_score(line: str, prev_line: str = "") -> int:
    low = str(line or "").lower()
    prev = str(prev_line or "").lower()
    score = 0
    if any(token in low for token in _TOTAL_LINE_KEYWORDS):
        score += 120
    if any(token in prev for token in _CONTRACT_LINE_KEYWORDS):
        score += 90
    if any(token in low for token in _CONTRACT_LINE_KEYWORDS):
        score += 70
    return score


def _line_decimal_amounts(line: str) -> list[Decimal]:
    out: list[Decimal] = []
    for match in _DECIMAL_AMOUNT_PATTERN.finditer(str(line or "")):
        dec = parse_money_decimal(match.group(1))
        if dec is not None and dec > Decimal("0"):
            out.append(dec.quantize(Decimal("0.01")))
    return out


def _extract_dual_currency_table_amounts(blob: str) -> dict[str, Decimal | None]:
    """When invoice table shows EUR + PLN columns, prefer the EUR (left) amount."""
    if not text_has_dual_currency_layout(blob):
        return {"net": None, "gross": None, "pln_gross": None}

    best_score = -1
    best_eur: Decimal | None = None
    best_pln: Decimal | None = None
    lines = str(blob or "").splitlines()
    for idx, line in enumerate(lines):
        prev = lines[idx - 1] if idx > 0 else ""
        score = _dual_currency_line_score(line, prev)
        amounts = _line_decimal_amounts(line)
        if len(amounts) >= 2:
            eur_candidate, pln_candidate = amounts[-2], amounts[-1]
            if _is_plausible_pln_eur_pair(eur_candidate, pln_candidate):
                pair_score = score + 40
                if pair_score > best_score:
                    best_score = pair_score
                    best_eur = eur_candidate
                    best_pln = pln_candidate
        if len(amounts) >= 3:
            left, middle, right = amounts[-3], amounts[-2], amounts[-1]
            if _amounts_close(left, middle) and _is_plausible_pln_eur_pair(middle, right):
                triple_score = score + 60
                if triple_score > best_score:
                    best_score = triple_score
                    best_eur = middle
                    best_pln = right

    if best_eur is None:
        return {"net": None, "gross": None, "pln_gross": None}
    return {
        "net": best_eur,
        "gross": best_eur,
        "pln_gross": best_pln,
    }


def _collect_dual_currency_pln_amounts(blob: str) -> set[Decimal]:
    amounts: set[Decimal] = set()
    for line in str(blob or "").splitlines():
        row = _line_decimal_amounts(line)
        if len(row) >= 2 and _is_plausible_pln_eur_pair(row[-2], row[-1]):
            amounts.add(row[-1])
        if len(row) >= 3 and _amounts_close(row[-3], row[-2]) and _is_plausible_pln_eur_pair(row[-2], row[-1]):
            amounts.add(row[-1])
    dual = _extract_dual_currency_table_amounts(blob)
    pln_gross = dual.get("pln_gross")
    if pln_gross is not None:
        amounts.add(pln_gross.quantize(Decimal("0.01")))
    return amounts


def _quantize_money(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return f"{value.quantize(Decimal('0.01'))}"


def detect_reverse_charge(text: str | None) -> bool:
    return bool(_REVERSE_CHARGE_PATTERN.search(str(text or "")))


def detect_zero_vat_net_invoice(text: str | None) -> bool:
    """Net invoice / reverse-charge style: explicit net prose and zero VAT on document."""
    blob = str(text or "").strip()
    if not blob:
        return False
    if detect_reverse_charge(blob):
        return True
    low = blob.lower()
    if "nettobetrag" not in low:
        return False
    if _PROSE_NETTO_BETRAG_PATTERN.search(blob) and _ZERO_VAT_NET_INVOICE_PATTERN.search(blob):
        return True
    return False


def _extract_prose_nettobetrag_amount(blob: str) -> Decimal | None:
    match = _PROSE_NETTO_BETRAG_PATTERN.search(blob)
    if not match:
        return None
    return parse_money_decimal(match.group(1))


def _amounts_mathematically_implausible(
    gross: Decimal | None,
    net: Decimal | None,
    vat: Decimal | None,
) -> bool:
    if gross is None or gross <= Decimal("0"):
        return False
    if net is not None and net > Decimal("0") and gross / net >= Decimal("20"):
        return True
    if vat is not None and vat > Decimal("0") and vat >= gross * Decimal("0.5"):
        return True
    if (
        net is not None
        and vat is not None
        and net > Decimal("0")
        and vat > Decimal("0")
        and net < Decimal("100")
        and gross > Decimal("1000")
    ):
        return True
    return False


def amounts_vat_consistent(
    gross: Decimal | None,
    net: Decimal | None,
    vat: Decimal | None,
    *,
    vat_percent: Decimal | None = None,
    tolerance: Decimal = _VAT_AMOUNT_TOLERANCE,
) -> bool:
    if gross is None:
        return False
    if net is None and vat is None:
        return True
    if net is None or vat is None:
        return False
    if abs((net + vat) - gross) > tolerance:
        return False
    if vat_percent is not None and net > Decimal("0") and vat > Decimal("0"):
        expected_vat = (net * vat_percent / Decimal("100")).quantize(Decimal("0.01"))
        if abs(expected_vat - vat) > tolerance:
            return False
    return True


def _apply_reverse_charge_amounts(out: dict[str, Any]) -> dict[str, Any]:
    gross = parse_money_decimal(out.get("value_gross_euro"))
    net = parse_money_decimal(out.get("value_net_euro"))
    anchor = gross if gross is not None else net
    if anchor is None:
        out["tax_exchange"] = True
        out["value_vat_euro"] = "0.00"
        out["value_vat_percent"] = "0.00"
        return out
    anchor = anchor.quantize(Decimal("0.01"))
    out["value_gross_euro"] = _quantize_money(anchor)
    out["value_net_euro"] = _quantize_money(anchor)
    out["value_vat_euro"] = "0.00"
    out["value_vat_percent"] = "0.00"
    out["tax_exchange"] = True
    return out


def detect_labeled_vat_summary(text: str | None) -> dict[str, str] | None:
    """Authoritative net/vat/gross from labeled invoice summary blocks (e.g. Microsoft Gebühren/MwSt/Summe)."""
    blob = str(text or "").strip()
    if not blob:
        return None
    summary = _extract_summary_block_amounts(blob)
    german_footer = _extract_german_invoice_footer_amounts(blob)
    net = german_footer.get("net") or summary.get("net")
    vat = german_footer.get("vat") or summary.get("vat")
    gross = german_footer.get("gross") or summary.get("gross")
    vat_dec = parse_money_decimal(_quantize_money(vat) if vat is not None else None)
    gross_dec = parse_money_decimal(_quantize_money(gross) if gross is not None else None)
    net_dec = parse_money_decimal(_quantize_money(net) if net is not None else None)
    if net_dec is None or gross_dec is None or vat_dec is None or vat_dec <= Decimal("0"):
        return None
    if not amounts_vat_consistent(gross_dec, net_dec, vat_dec):
        return None
    result: dict[str, str] = {
        "net": _quantize_money(net_dec) or "",
        "vat": _quantize_money(vat_dec) or "",
        "gross": _quantize_money(gross_dec) or "",
    }
    vat_percent = german_footer.get("vat_percent") or summary.get("vat_percent")
    if vat_percent is not None:
        result["vat_percent"] = _quantize_money(vat_percent) or ""
    return result


def reconcile_invoice_amount_fields(
    fields: dict[str, Any] | None,
    *,
    currency: str | None = None,
    text: str | None = None,
    trust_labeled: bool = False,
) -> dict[str, Any]:
    """Linear amount-only pipeline: buzzword amounts -> reverse charge -> VAT validation."""
    out = dict(fields or {})
    cur = str(currency or out.get("currency") or "EUR").strip().upper() or "EUR"
    blob = str(text or "").strip()
    flags = list(out.get("validation_flags") or [])

    labeled_summary = detect_labeled_vat_summary(blob) if blob else None
    if labeled_summary:
        out["value_net_euro"] = labeled_summary["net"]
        out["value_vat_euro"] = labeled_summary["vat"]
        out["value_gross_euro"] = labeled_summary["gross"]
        if labeled_summary.get("vat_percent"):
            out["value_vat_percent"] = labeled_summary["vat_percent"]
        out["tax_exchange"] = False
        flags.append("amounts_from_labeled_summary")
        out["validation_flags"] = sorted(set(flags))
        out["currency"] = cur
        return out

    reverse_charge = (
        bool(out.get("tax_exchange"))
        or detect_reverse_charge(blob)
        or detect_zero_vat_net_invoice(blob)
    )

    if reverse_charge:
        out = _apply_reverse_charge_amounts(out)
        out["currency"] = cur
        return out

    gross = parse_money_decimal(out.get("value_gross_euro"))
    net = parse_money_decimal(out.get("value_net_euro"))
    vat = parse_money_decimal(out.get("value_vat_euro"))
    if _amounts_mathematically_implausible(gross, net, vat):
        prose_net = _extract_prose_nettobetrag_amount(blob) if blob else None
        anchor = gross or prose_net or net
        if anchor is not None:
            out = _apply_reverse_charge_amounts({**out, "value_gross_euro": _quantize_money(anchor)})
            out["validation_flags"] = sorted(
                set((out.get("validation_flags") or []) + ["amounts_reconciled_implausible_net_vat"])
            )
            out["currency"] = cur
            return out

    out = normalize_invoice_amounts(
        out,
        currency=cur,
        text=blob or None,
        trust_labeled=trust_labeled,
    )
    gross = parse_money_decimal(out.get("value_gross_euro"))
    net = parse_money_decimal(out.get("value_net_euro"))
    vat = parse_money_decimal(out.get("value_vat_euro"))
    vat_pct = parse_money_decimal(out.get("value_vat_percent"))
    rates = _VAT_TRIANGULATION_RATES_PLN if cur == "PLN" else _VAT_TRIANGULATION_RATES

    if amounts_vat_consistent(gross, net, vat, vat_percent=vat_pct):
        out["currency"] = cur
        return out

    flags = list(out.get("validation_flags") or [])
    if blob:
        triangulated = _triangulate_vat_amounts(_collect_positive_document_amounts(blob), rates=rates)
        tg = triangulated.get("gross")
        tn = triangulated.get("net")
        tv = triangulated.get("vat")
        tp = triangulated.get("vat_percent")
        if tg is not None and tn is not None and tv is not None and amounts_vat_consistent(tg, tn, tv, vat_percent=tp):
            out["value_gross_euro"] = _quantize_money(tg)
            out["value_net_euro"] = _quantize_money(tn)
            out["value_vat_euro"] = _quantize_money(tv)
            if tp is not None:
                out["value_vat_percent"] = _quantize_money(tp)
            out["tax_exchange"] = False
            flags.append("amounts_reconciled_triangulation")
            out["validation_flags"] = sorted(set(flags))
            out["currency"] = cur
            return out

    if gross is not None and net is not None and vat is None:
        diff = (gross - net).quantize(Decimal("0.01"))
        if diff >= Decimal("0"):
            out["value_vat_euro"] = _quantize_money(diff)
            vat = diff

    gross = parse_money_decimal(out.get("value_gross_euro"))
    net = parse_money_decimal(out.get("value_net_euro"))
    vat = parse_money_decimal(out.get("value_vat_euro"))
    if _amounts_mathematically_implausible(gross, net, vat):
        anchor = gross or (_extract_prose_nettobetrag_amount(blob) if blob else None)
        if anchor is not None:
            out = _apply_reverse_charge_amounts({**out, "value_gross_euro": _quantize_money(anchor)})
            flags.append("amounts_reconciled_implausible_net_vat")
            out["validation_flags"] = sorted(set(flags))
            out["currency"] = cur
            return out

    if gross is not None and net is not None and vat is not None and not amounts_vat_consistent(gross, net, vat, vat_percent=vat_pct):
        for rate in rates:
            if net <= Decimal("0"):
                continue
            expected_vat = (net * rate / Decimal("100")).quantize(Decimal("0.01"))
            expected_gross = (net + expected_vat).quantize(Decimal("0.01"))
            if abs(expected_gross - gross) <= _VAT_AMOUNT_TOLERANCE and _amount_near_value(
                _collect_positive_document_amounts(blob) if blob else set(),
                expected_vat,
            ):
                out["value_vat_euro"] = _quantize_money(expected_vat)
                out["value_vat_percent"] = _quantize_money(rate)
                flags.append("amounts_reconciled_vat_rate")
                break

    gross = parse_money_decimal(out.get("value_gross_euro"))
    net = parse_money_decimal(out.get("value_net_euro"))
    vat = parse_money_decimal(out.get("value_vat_euro"))
    vat_pct = parse_money_decimal(out.get("value_vat_percent"))
    if gross is not None and net is not None and vat is not None and not amounts_vat_consistent(gross, net, vat, vat_percent=vat_pct):
        if (
            vat > Decimal("0")
            and gross is not None
            and net is not None
            and abs(net - gross) <= Decimal("0.03")
        ):
            fixed_net = (gross - vat).quantize(Decimal("0.01"))
            if fixed_net > Decimal("0") and amounts_vat_consistent(gross, fixed_net, vat, vat_percent=vat_pct):
                out["value_net_euro"] = _quantize_money(fixed_net)
                out["tax_exchange"] = False
                flags.append("amounts_reconciled_net_from_gross_minus_vat")
                out["validation_flags"] = sorted(set(flags))
                out["currency"] = cur
                return out
        if vat == Decimal("0") or (vat_pct is not None and vat_pct == Decimal("0")):
            out = _apply_reverse_charge_amounts(out)
            flags.append("amounts_reconciled_reverse_charge_zero_vat")
        else:
            flags.append("invoice_amounts_printed_mismatch")

    if flags:
        out["validation_flags"] = sorted(set(flags))
    gross = parse_money_decimal(out.get("value_gross_euro"))
    net = parse_money_decimal(out.get("value_net_euro"))
    vat = parse_money_decimal(out.get("value_vat_euro"))
    if vat is not None and vat > Decimal("0"):
        out["tax_exchange"] = False
    elif gross is not None and net is not None and vat is not None and vat == Decimal("0"):
        out["tax_exchange"] = bool(out.get("tax_exchange"))
    out["currency"] = cur
    return out


def normalize_invoice_amounts(
    fields: dict[str, Any] | None,
    *,
    currency: str | None = None,
    text: str | None = None,
    trust_labeled: bool = False,
) -> dict[str, Any]:
    """Normalize net/vat/gross breakdown and fix common OCR errors."""
    out = dict(fields or {})
    cur = str(currency or out.get("currency") or "EUR").strip().upper() or "EUR"

    def dec(key: str) -> Decimal | None:
        return parse_money_decimal(out.get(key))

    gross = dec("value_gross_euro")
    net = dec("value_net_euro")
    vat = dec("value_vat_euro")
    vat_pct = dec("value_vat_percent")
    tax_exchange = bool(out.get("tax_exchange"))

    if detect_reverse_charge(text):
        tax_exchange = True
        out["tax_exchange"] = True

    if tax_exchange:
        out = _apply_reverse_charge_amounts({**out, "tax_exchange": True})
        out["currency"] = cur
        return out

    if trust_labeled and gross is not None and net is not None and vat is not None:
        expected_gross = (net + vat).quantize(Decimal("0.01"))
        if abs(expected_gross - gross) > Decimal("0.05"):
            out["validation_flags"] = list(
                set((out.get("validation_flags") or []) + ["invoice_amounts_printed_mismatch"])
            )
        out["value_gross_euro"] = _quantize_money(gross)
        out["value_net_euro"] = _quantize_money(net)
        out["value_vat_euro"] = _quantize_money(vat)
        if vat_pct is not None:
            out["value_vat_percent"] = _quantize_money(vat_pct)
        out["tax_exchange"] = tax_exchange or vat == Decimal("0")
        out["currency"] = cur
        return out

    if gross is not None and vat is not None and gross == vat and gross > Decimal("0"):
        vat = Decimal("0")
        tax_exchange = True
        out["validation_flags"] = list(set((out.get("validation_flags") or []) + ["vat_equals_gross_corrected"]))

    if net is not None and vat is not None and net == vat and net > Decimal("0"):
        vat = None
        out["validation_flags"] = list(set((out.get("validation_flags") or []) + ["vat_equals_net_corrected"]))

    if gross is not None and net is not None and vat is None:
        diff = gross - net
        if diff >= Decimal("0"):
            vat = diff.quantize(Decimal("0.01"))

    if gross is None and net is not None and vat is not None:
        gross = (net + vat).quantize(Decimal("0.01"))

    if net is None and gross is not None and vat is not None:
        net = (gross - vat).quantize(Decimal("0.01"))
        if net < Decimal("0"):
            net = None

    if net is None and gross is not None and (vat is None or vat == Decimal("0") or tax_exchange):
        net = gross.quantize(Decimal("0.01"))
        vat = Decimal("0.00")
        tax_exchange = True

    if tax_exchange and gross is not None:
        net = gross.quantize(Decimal("0.01"))
        vat = Decimal("0.00")
    elif tax_exchange and net is not None and gross is None:
        gross = net.quantize(Decimal("0.01"))
        vat = Decimal("0.00")

    if vat is None and gross is not None and net is not None:
        diff = gross - net
        if diff >= Decimal("0"):
            vat = diff.quantize(Decimal("0.01"))

    if gross is not None and net is not None and vat is not None:
        if net > gross:
            net, gross = gross, net
        if vat > gross:
            vat = Decimal("0.00")
            tax_exchange = True
        expected_gross = (net + vat).quantize(Decimal("0.01"))
        if abs(expected_gross - gross) > Decimal("0.05") and vat_pct is not None and net > Decimal("0"):
            expected_vat = (net * vat_pct / Decimal("100")).quantize(Decimal("0.01"))
            if abs(expected_vat - vat) <= Decimal("0.05"):
                gross = (net + expected_vat).quantize(Decimal("0.01"))
                vat = expected_vat

    if vat is not None and vat == Decimal("0"):
        tax_exchange = True

    out["value_gross_euro"] = _quantize_money(gross)
    out["value_net_euro"] = _quantize_money(net)
    out["value_vat_euro"] = _quantize_money(vat)
    if vat_pct is not None:
        out["value_vat_percent"] = _quantize_money(vat_pct)
    out["tax_exchange"] = tax_exchange
    out["currency"] = cur
    return out


def _extract_amount_from_buzzword_regexes(blob: str, regexes: list[re.Pattern[str]]) -> Decimal | None:
    for pattern in regexes:
        match = pattern.search(blob)
        if not match:
            continue
        raw = match.group(1) if match.groups() else match.group(0)
        dec = parse_money_decimal(raw)
        if dec is not None:
            return dec
    return None


def _extract_net_from_buzzword_regexes(blob: str, regexes: list[re.Pattern[str]]) -> Decimal | None:
    return _extract_amount_from_buzzword_regexes(blob, regexes)


def _label_context_is_negative_offset(blob: str, start: int) -> bool:
    ctx = blob[max(0, start - 70) : start].lower()
    if re.search(r"-\s*$", ctx):
        return True
    return any(token in ctx for token in KEYWORD_NEGATIVE_OFFSET)


def _context_is_weight_not_amount(blob: str, start: int, end: int) -> bool:
    window = blob[max(0, start - 40) : min(len(blob), end + 16)].lower()
    if any(token in window for token in _WEIGHT_CONTEXT_TOKENS):
        return True
    after = blob[end : min(len(blob), end + 8)].lower()
    return bool(re.match(r"\s*kg\b", after))


def _context_amount_is_vat_rate(blob: str, start: int, end: int) -> bool:
    after = blob[end : min(len(blob), end + 6)].lower()
    if re.match(r"\s*%\b", after):
        return True
    before = blob[max(0, start - 24) : start].lower()
    return bool(re.search(r"(?:ust|mwst|vat)\.?\s*$", before))


def _extract_german_invoice_footer_amounts(blob: str) -> dict[str, Decimal | None]:
    """High-priority labeled footer lines common on German supplier invoices."""
    out: dict[str, Decimal | None] = {
        "net": None,
        "vat": None,
        "gross": None,
        "vat_percent": None,
        "labeled": False,
    }
    header_match = _DE_NETTO_MWST_GESAMT_HEADER_PATTERN.search(blob)
    if header_match:
        window = blob[header_match.end() : header_match.end() + 120]
        row_match = _DE_NETTO_MWST_GESAMT_ROW_PATTERN.search(window)
        if row_match:
            net = parse_money_decimal(row_match.group(1))
            vat = parse_money_decimal(row_match.group(2))
            gross = parse_money_decimal(row_match.group(3))
            if (
                net is not None
                and vat is not None
                and gross is not None
                and gross >= net >= Decimal("0")
                and gross >= vat >= Decimal("0")
            ):
                out["net"] = net
                out["vat"] = vat
                out["gross"] = gross
                out["labeled"] = True
                if net > Decimal("0"):
                    implied = (vat * Decimal("100") / net).quantize(Decimal("0.01"))
                    if implied in _VAT_TRIANGULATION_RATES:
                        out["vat_percent"] = implied
                return out
    net_match = _DE_POSITIONEN_NETTO_PATTERN.search(blob)
    if net_match:
        out["net"] = parse_money_decimal(net_match.group(1))
        out["labeled"] = True
    gross_match = _DE_ENDSUMME_PATTERN.search(blob)
    if gross_match:
        before = blob[max(0, gross_match.start() - 90) : gross_match.start()].lower()
        if not re.search(r"summe\s+netto\s+mwst", before):
            out["gross"] = parse_money_decimal(gross_match.group(1))
            out["labeled"] = True
    prose_match = _DE_MWST_PROSE_ON_NET_PATTERN.search(blob)
    if prose_match and out["net"] is None and out["vat"] is None:
        out["net"] = parse_money_decimal(prose_match.group("net"))
        out["vat"] = parse_money_decimal(prose_match.group("vat"))
        out["vat_percent"] = parse_money_decimal(prose_match.group("rate"))
        out["labeled"] = True
        if out["gross"] is None and out["net"] is not None and out["vat"] is not None:
            out["gross"] = (out["net"] + out["vat"]).quantize(Decimal("0.01"))
    for pattern in (_DE_UST_LINE_PATTERN, _DE_UST_ALT_PATTERN):
        ust_match = pattern.search(blob)
        if not ust_match:
            continue
        out["vat_percent"] = parse_money_decimal(ust_match.group("rate"))
        out["vat"] = parse_money_decimal(ust_match.group("vat"))
        out["labeled"] = True
        break
    return out


def _parse_labeled_amount(pattern: re.Pattern[str], window: str) -> Decimal | None:
    match = pattern.search(window)
    if not match:
        return None
    return parse_money_decimal(match.group(1))


def _extract_summary_block_amounts(blob: str) -> dict[str, Decimal | None]:
    best: dict[str, Decimal | None] = {"net": None, "vat": None, "gross": None}
    best_score = -1
    for header in _SUMMARY_BLOCK_HEADER.finditer(blob):
        window = blob[header.start() : header.start() + 700]
        net = _parse_labeled_amount(_LABELED_NET_PATTERN, window)
        vat = _parse_labeled_amount(_LABELED_VAT_PATTERN, window)
        gross = _parse_labeled_amount(_LABELED_GROSS_PATTERN, window)
        score = sum(1 for value in (net, vat, gross) if value is not None)
        if score > best_score:
            best_score = score
            best = {"net": net, "vat": vat, "gross": gross}
        if score == 3 and net is not None and vat is not None and gross is not None:
            if gross >= net and gross >= vat:
                return best
    if best_score >= 2:
        return best
    return {"net": None, "vat": None, "gross": None}


def _collect_positive_document_amounts(blob: str) -> set[Decimal]:
    amounts: set[Decimal] = set()
    for dec, _raw, start, _end, _hint in iter_invoice_amount_candidates(blob):
        if dec <= Decimal("0"):
            continue
        if _label_context_is_negative_offset(blob, start):
            continue
        amounts.add(dec.quantize(Decimal("0.01")))
    return amounts


def _amount_near_value(amounts: set[Decimal], target: Decimal, *, tolerance: Decimal = _VAT_AMOUNT_TOLERANCE) -> bool:
    for candidate in amounts:
        if abs(candidate - target) <= tolerance:
            return True
    return False


def _triangulate_vat_amounts(amounts: set[Decimal], *, rates: tuple[Decimal, ...] = _VAT_TRIANGULATION_RATES) -> dict[str, Decimal | None]:
    if len(amounts) < 2:
        return {"net": None, "vat": None, "gross": None, "vat_percent": None}
    for gross_candidate in sorted(amounts, reverse=True)[:12]:
        for rate in rates:
            divisor = Decimal("100") + rate
            net_calc = (gross_candidate * Decimal("100") / divisor).quantize(Decimal("0.01"))
            vat_calc = (gross_candidate * rate / divisor).quantize(Decimal("0.01"))
            if not _amount_near_value(amounts, net_calc) or not _amount_near_value(amounts, vat_calc):
                continue
            return {
                "gross": gross_candidate,
                "net": net_calc,
                "vat": vat_calc,
                "vat_percent": rate,
            }
    return {"net": None, "vat": None, "gross": None, "vat_percent": None}


def _extract_pln_amount_summary(blob: str) -> dict[str, Decimal | None]:
    for pattern in (_PLN_MWST_SUMMARY_PATTERN, _PLN_TOTALS_ROW_PATTERN):
        match = pattern.search(blob)
        if not match:
            continue
        groups = match.groups()
        rate_raw = groups[0] if pattern is _PLN_MWST_SUMMARY_PATTERN else None
        amount_groups = groups[1:] if pattern is _PLN_MWST_SUMMARY_PATTERN else groups
        if len(amount_groups) < 3:
            continue
        net = parse_money_decimal(amount_groups[0])
        vat = parse_money_decimal(amount_groups[1])
        gross = parse_money_decimal(amount_groups[2])
        if net is None or vat is None or gross is None:
            continue
        if gross >= net >= Decimal("0") and gross >= vat >= Decimal("0"):
            vat_percent = parse_money_decimal(rate_raw) if rate_raw else None
            if vat_percent is None and net > Decimal("0"):
                vat_percent = (vat * Decimal("100") / net).quantize(Decimal("0.01"))
            return {"net": net, "vat": vat, "gross": gross, "vat_percent": vat_percent}
    gross_match = _PLN_GROSS_ONLY_PATTERN.search(blob)
    if gross_match:
        gross = parse_money_decimal(gross_match.group(1))
        if gross is not None:
            return {"net": None, "vat": None, "gross": gross, "vat_percent": None}
    return {"net": None, "vat": None, "gross": None, "vat_percent": None}


def _currency_hint_from_context(ctx: str) -> str | None:
    low = str(ctx or "").lower()
    if _EUR_CURRENCY_RE.search(low):
        return "eur"
    if _PLN_CURRENCY_RE.search(low):
        return "pln"
    return None


def _currency_hint_around_amount(blob: str, start: int, end: int) -> str | None:
    before = blob[max(0, start - 40) : start].lower()
    after = blob[end : min(len(blob), end + 16)].lower()
    pln_before = re.search(r"\bpln\b", before)
    eur_before = re.search(r"(€|\beur\b)", before)
    if pln_before and (not eur_before or pln_before.start() > eur_before.start()):
        return "pln"
    if re.search(r"(€|\beur\b)", after):
        return "eur"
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


def _extract_correction_invoice_gross(blob: str) -> Decimal | None:
    """Extract the correction total from KORREKTURFAKTURA / FAKTURA KORYGUJĄCA documents.

    Unlike the regular EUR-total extractor, this accepts negative amounts because
    correction invoices (credit notes) typically carry a negative gross total.
    Only called when the document contains correction markers.
    """
    if not _CORRECTION_INVOICE_MARKERS.search(blob):
        return None
    for pattern in _CORRECTION_INVOICE_GROSS_PATTERNS:
        match = pattern.search(blob)
        if not match:
            continue
        amount = parse_money_decimal(match.group(1))
        if amount is not None and amount != Decimal("0"):
            return amount.quantize(Decimal("0.01"))
    return None


def _extract_explicit_eur_total(blob: str) -> Decimal | None:
    for pattern in _EUR_LABELED_TOTAL_PATTERNS:
        match = pattern.search(blob)
        if not match:
            continue
        amount = parse_money_decimal(match.group(1))
        if amount is not None and amount > Decimal("0"):
            return amount.quantize(Decimal("0.01"))
    footer = _EXPLICIT_EUR_AMOUNT_FOOTER_PATTERN.search(blob)
    if footer:
        amount = parse_money_decimal(footer.group(1))
        if amount is not None and amount > Decimal("0"):
            return amount.quantize(Decimal("0.01"))
    return None


def is_amount_match_excluded(blob: str, match: re.Match[str], *, dec: Decimal) -> bool:
    start, end = match.start(), match.end()
    if _context_is_weight_not_amount(blob, start, end):
        return True
    if _context_amount_is_vat_rate(blob, start, end):
        return True
    after = blob[end : min(len(blob), end + 8)]
    if re.match(r"\.\d{2,4}\b", after):
        return True
    # Guard: a bare year integer (1900–2099) is never a valid invoice amount.
    if dec == dec.to_integral_value() and 1900 <= int(dec) <= 2099:
        return True
    window_start = max(0, start - 8)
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
    dual_currency = text_has_dual_currency_layout(blob)
    if currency_hint == "eur":
        score += 80
    elif currency_hint == "pln":
        score += 80 if require_currency == "pln" else -50
    if dual_currency:
        before = blob[max(0, start - 30) : start].lower()
        if re.search(r"\bpln\b", before) and not re.search(r"(€|\beur\b)", before):
            score -= 120
        if re.search(r"(do\s+zap[lł]aty|razem\s*:|razem\s+eur)", before):
            score += 60
        if re.search(r"(€|\beur\b)", before[-18:]):
            score += 40
    if any(k in ctx for k in KEYWORD_TOTAL):
        score += 50
    if any(k in ctx for k in net_keywords):
        score += 35
    if any(k in ctx for k in KEYWORD_NON_TOTAL):
        score -= 15
    if _label_context_is_negative_offset(blob, start):
        score -= 80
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
    if cur == "eur" and text_has_dual_currency_layout(blob):
        dual = _extract_dual_currency_table_amounts(blob)
        if dual.get("gross") is not None:
            return _quantize_money(dual["gross"])
        explicit = _extract_explicit_eur_total(blob)
        if explicit is not None:
            return f"{explicit.quantize(Decimal('0.01'))}"
    net_keywords, _regexes = _load_net_amount_buzzwords(db)
    pln_side_amounts = _collect_dual_currency_pln_amounts(blob) if text_has_dual_currency_layout(blob) else set()
    best: tuple[int, Decimal] | None = None
    for dec, _raw, start, end, hint in iter_invoice_amount_candidates(blob):
        if cur == "eur" and dec.quantize(Decimal("0.01")) in pln_side_amounts:
            continue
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
    # Normalize spaced minus sign before any amount parsing: "- 532,00" → "-532,00"
    blob = re.sub(r"(?<![a-zA-Z0-9])-\s+(\d)", r"-\1", blob)

    if text_has_dual_currency_layout(blob):
        preferred_currency = "eur"
    elif text_has_both_eur_and_pln(blob):
        preferred_currency = "eur"
    elif preferred_currency is None and text_has_pln_without_eur(blob):
        preferred_currency = "pln"
    preferred = str(preferred_currency or "").strip().lower() or None
    dual_table = _extract_dual_currency_table_amounts(blob) if text_has_dual_currency_layout(blob) else {}
    pln_side_amounts = _collect_dual_currency_pln_amounts(blob) if text_has_dual_currency_layout(blob) else set()
    explicit_eur_total = _extract_explicit_eur_total(blob) if text_has_dual_currency_layout(blob) else None
    net_keywords, net_regexes = _load_net_amount_buzzwords(db)
    gross_keywords = _load_gross_amount_buzzwords(db)
    vat_keywords = _load_vat_amount_buzzwords(db)
    gross_regexes = _load_gross_amount_regexes(db)
    vat_regexes = _load_vat_amount_regexes(db)

    rows: list[tuple[Decimal, str | None, int]] = []
    for dec, _raw, start, _end, hint in iter_invoice_amount_candidates(blob):
        rows.append((dec, hint, start))

    summary = _extract_summary_block_amounts(blob)
    german_footer = _extract_german_invoice_footer_amounts(blob)
    pln_summary = _extract_pln_amount_summary(blob) if preferred == "pln" or text_has_pln_without_eur(blob) else {}
    correction_gross = _extract_correction_invoice_gross(blob)
    gross: Decimal | None = german_footer.get("gross") or summary.get("gross") or pln_summary.get("gross")
    net: Decimal | None = german_footer.get("net") or summary.get("net") or pln_summary.get("net")
    vat: Decimal | None = german_footer.get("vat") or summary.get("vat") or pln_summary.get("vat")
    vat_percent: Decimal | None = german_footer.get("vat_percent") or pln_summary.get("vat_percent")
    labeled_footer = bool(german_footer.get("labeled"))
    has_reverse_charge = detect_reverse_charge(blob)
    zero_vat_net_invoice = detect_zero_vat_net_invoice(blob)
    prose_net = _extract_prose_nettobetrag_amount(blob)

    if correction_gross is not None:
        # Correction invoice (KORREKTURFAKTURA / FAKTURA KORYGUJĄCA): use labeled total as gross.
        # Net equals gross (correction is the full adjustment); VAT = 0 (correction offset).
        gross = correction_gross
        if net is None:
            net = correction_gross
        if vat is None:
            vat = Decimal("0.00")
        labeled_footer = True
    elif explicit_eur_total is not None:
        gross = explicit_eur_total
        net = explicit_eur_total
        vat = Decimal("0.00")
        vat_percent = Decimal("0.00")
        labeled_footer = True
    elif dual_table.get("gross") is not None and preferred == "eur":
        # dual_table["gross"] is the best EUR amount found in the table (could be per-item net
        # OR a labeled total row).  Do NOT unconditionally set vat=0: invoices with 23% VAT
        # will have a separate EUR brutto that triangulation can find from the EUR-only pool.
        # Use the dual_table value only as a net/gross HINT; let triangulation correct it.
        if gross is None:
            gross = dual_table["gross"]
        if net is None:
            net = dual_table.get("net") or gross
        # labeled_footer stays False so triangulation runs and can override with
        # a VAT-consistent EUR triple (net + VAT → gross) when present.

    if prose_net is not None and (zero_vat_net_invoice or has_reverse_charge):
        gross = prose_net.quantize(Decimal("0.01"))
        net = gross
        vat = Decimal("0.00")
        vat_percent = Decimal("0.00")
        labeled_footer = True

    if net is None:
        net = _extract_amount_from_buzzword_regexes(blob, net_regexes)
    if vat is None:
        vat = _extract_amount_from_buzzword_regexes(blob, vat_regexes)
    if gross is None:
        gross = _extract_amount_from_buzzword_regexes(blob, gross_regexes)

    for val, currency_hint, start in rows:
        if preferred == "pln" and currency_hint == "eur":
            continue
        if preferred != "pln" and currency_hint == "pln":
            continue
        if preferred == "eur" and val.quantize(Decimal("0.01")) in pln_side_amounts:
            continue
        if _label_context_is_negative_offset(blob, start):
            continue
        if _context_is_weight_not_amount(blob, start, start + len(str(val))):
            continue
        label_ctx = blob[max(0, start - 45) : start].lower()
        if gross is None and any(k in label_ctx for k in gross_keywords):
            if re.search(r":\s*$", label_ctx) or "summe" in label_ctx or "zu zahlen" in label_ctx or "endsumme" in label_ctx:
                gross = val
        if net is None and any(k in label_ctx for k in net_keywords):
            if _context_is_weight_not_amount(blob, start, start + 8):
                continue
            if re.search(r":\s*$", label_ctx) or any(k in label_ctx for k in ("gebühren", "gebuehren", "charges", "fees", "positionen netto")):
                net = val
        if vat is None and any(k in label_ctx for k in vat_keywords) and not re.search(
            r"reverse\s*charge|steuerschuldnerschaft", label_ctx, flags=re.I
        ):
            if not _context_amount_is_vat_rate(blob, start, start + 8):
                vat = val
        if vat_percent is None and any(k in label_ctx for k in vat_keywords):
            pct_match = re.search(r"(\d{1,2}(?:[.,]\d{1,2})?)\s*%", label_ctx)
            if pct_match:
                vat_percent = parse_money_decimal(pct_match.group(1))

    positive_amounts = _collect_positive_document_amounts(blob)
    # For EUR invoices with a dual-currency table, remove PLN-side amounts from the
    # triangulation pool so that PLN net/vat/gross triples (e.g. 12041/2769/14810)
    # do not shadow the correct EUR triple (e.g. 2862/658/3520).
    eur_pool = (positive_amounts - pln_side_amounts) if (preferred == "eur" and pln_side_amounts) else positive_amounts
    triangulation_rates = _VAT_TRIANGULATION_RATES_PLN if preferred == "pln" else _VAT_TRIANGULATION_RATES
    if not labeled_footer:
        triangulated = _triangulate_vat_amounts(eur_pool, rates=triangulation_rates)
        # A VAT-consistent EUR triple overrides whatever dual_table set as gross/net hints.
        if triangulated.get("gross") is not None and triangulated.get("net") is not None and triangulated.get("vat") is not None:
            gross = triangulated["gross"]
            net = triangulated["net"]
            vat = triangulated["vat"]
            if vat_percent is None and triangulated.get("vat_percent") is not None:
                vat_percent = triangulated["vat_percent"]
        else:
            if gross is None and triangulated.get("gross") is not None:
                gross = triangulated["gross"]
            if net is None and triangulated.get("net") is not None:
                net = triangulated["net"]
            if vat is None and triangulated.get("vat") is not None:
                vat = triangulated["vat"]
            if vat_percent is None and triangulated.get("vat_percent") is not None:
                vat_percent = triangulated["vat_percent"]

    if gross is None:
        if preferred == "pln":
            gross_raw = extract_total_for_currency(blob, "pln", db=db)
        elif preferred == "eur" or explicit_eur_total is not None:
            gross_raw = extract_total_for_currency(blob, "eur", db=db)
        else:
            gross_raw = extract_best_invoice_amount(blob, db=db)
        gross = parse_money_decimal(gross_raw) if gross_raw else None

    if vat is None and gross is not None and net is not None:
        diff = gross - net
        if diff >= Decimal("0"):
            vat = diff.quantize(Decimal("0.01"))

    if net is None and gross is not None and vat is not None:
        net = (gross - vat).quantize(Decimal("0.01"))
        if net < Decimal("0"):
            net = None

    if net is None and gross is not None and vat is None and not has_reverse_charge:
        pass  # leave net unset; normalize_invoice_amounts may derive later

    if has_reverse_charge and gross is not None:
        if net is None:
            net = gross.quantize(Decimal("0.01"))
        vat = Decimal("0.00")
        vat_percent = Decimal("0.00")

    if zero_vat_net_invoice and gross is not None:
        net = gross.quantize(Decimal("0.01"))
        vat = Decimal("0.00")
        vat_percent = Decimal("0.00")

    if vat_percent is None and net is not None and vat is not None and net > Decimal("0"):
        implied = (vat * Decimal("100") / net).quantize(Decimal("0.01"))
        allowed_rates = _VAT_TRIANGULATION_RATES_PLN if preferred == "pln" else _VAT_TRIANGULATION_RATES
        if implied in allowed_rates:
            vat_percent = implied

    tax_exchange = (vat is None) or (vat == Decimal("0")) or has_reverse_charge or zero_vat_net_invoice
    normalized = reconcile_invoice_amount_fields(
        {
            "value_gross_euro": _quantize_money(gross),
            "value_net_euro": _quantize_money(net),
            "value_vat_euro": _quantize_money(vat),
            "value_vat_percent": _quantize_money(vat_percent),
            "tax_exchange": tax_exchange,
            "currency": preferred.upper() if preferred else None,
        },
        currency=preferred.upper() if preferred else None,
        text=blob,
        trust_labeled=labeled_footer and gross is not None and net is not None and vat is not None,
    )
    return {
        "gross": normalized.get("value_gross_euro"),
        "net": normalized.get("value_net_euro"),
        "vat": normalized.get("value_vat_euro"),
        "vat_percent": normalized.get("value_vat_percent"),
        "tax_exchange": normalized.get("tax_exchange"),
    }
