"""Invoice document type Bool/Heuristik matcher.

This module is the consolidated entry point for invoice classification field
extraction. It owns the deterministic Boolean knot chain for invoices and
delegates the heavy field-policy work to :mod:`app.services.invoice_policy_engine`.

Knots (in order):
    1. text_available
    2. invoice_no_detected
    3. invoice_no_confident
    4. invoice_date_detected (mandatory; see sprint 2)
    5. invoice_date_confident
    6. amounts_consistent_net_vat_gross
    7. currency_normalized
    8. vat_mode_detected
    9. duplicate_hash
    10. duplicate_business_key
    11. mahnung_with_reference

LLM policy (mailstage-master-konsolidiert):
    LLM is invoked only as a fallback when a knot is below confidence. The
    LLM proposal is fed back through the Bool chain and only accepted if the
    revalidation succeeds.
"""
from __future__ import annotations

import logging
import re
import time
from decimal import Decimal
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_value_buzzword import DocumentValueBuzzword
from app.schemas.invoice_policy import (
    InvoiceInputContext,
    InvoiceProposalSet,
)
from app.services.invoice_policy_engine import evaluate_policy
from app.services.invoice_amount_extract import (
    extract_best_invoice_amount as _extract_best_invoice_amount_raw,
    extract_invoice_amount_breakdown as _extract_invoice_amount_breakdown_raw,
    extract_total_for_currency as _extract_total_for_currency_raw,
    normalize_invoice_amounts,
)
from app.services.money_parse import parse_money_decimal

from app.services.matchers.invoice_party_extract import looks_like_recipient_label_garbage
from app.services.matchers.types import Decision, InputContext

logger = logging.getLogger(__name__)

BUZZWORD_CACHE_TTL_SECONDS = 300
_INVOICE_NR_PATTERN_CACHE: dict[str, Any] = {"loaded_at": 0.0, "patterns": []}

_INVOICE_NO_LABELS = (
    "rechnungsnr",
    "rechnungs-nr",
    "rechnungs nr",
    "rechnungsnummer",
    "rechnung nr",
    "rechnung-nr",
    "invoice no",
    "invoice number",
    "faktura nr",
    "faktura numer",
    "numer faktury",
    "fv nr",
)

_CORRECTION_TERMS = (
    "rechnungskorrektur",
    "korrekturrechnung",
    "korrekturfaktura",
    "gutschrift",
    "credit note",
    "correction invoice",
    "faktura korygująca",
    "faktura korygujaca",
)

_INVOICE_DATE_LABELS = (
    "rechnungsdatum",
    "datum der rechnung",
    "invoice date",
    "date of invoice",
    "data wystawienia",
    "data faktury",
    "data sprzedazy",
    "data sprzedaży",
)

_INVOICE_DATE_PATTERNS = (
    re.compile(r"\b(\d{2})[./-](\d{2})[./-](\d{4})\b"),  # DD.MM.YYYY / DD/MM/YYYY / DD-MM-YYYY
    re.compile(r"\b(\d{4})[./-](\d{2})[./-](\d{2})\b"),  # YYYY-MM-DD
)

_DEFAULT_INVOICE_NR_PATTERNS = [
    # „Rechnung-Nr.“ / „Rechnungs-Nr.“ / „Rechnungsnr.“
    r"\brechnung[\s.\-]*nr\.?\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
    r"\brechnungs[\s.\-]*nr\.?\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
    r"\brechnung(?:\s+(?:nr\.?|nummer))?\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
    r"\brechnungsnummer\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
    r"\binvoice(?:\s*(?:no\.?|number|nr\.?))?\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
    r"\bfaktura(?:\s+(?:nr\.?|numer))?\s*[:#\-/]?\s*((?:FV\s*)?[0-9]{1,4}[./-][0-9]{1,2}(?:[./-][0-9]{1,4})?)",
    r"\brechnung(?:\s+(?:nummer|nr\.?))?\s*[:#\-/]?\s*((?:FV\s*)?[0-9]{1,4}[./-][0-9]{1,2}(?:[./-][0-9]{1,4})?)",
    r"\bfv\s*([0-9]{1,4}[./-][0-9]{1,2}(?:[./-][0-9]{1,4})?)",
    r"\b(?:numer\s+faktury|nr\s+faktury)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
]

_INVOICE_DATE_MIN_YEAR = 1995

_TAX_ID_LABEL_PATTERN = re.compile(
    r"(?i)(?:"
    r"ust[\s.\-]*id(?:\s*nr\.?)?|umsatzsteuer[\s.\-]*identifikationsnummer|"
    r"vat\s*(?:id|no\.?|number)?|tax\s*id(?:entification)?(?:\s*no\.?)?|"
    r"nip|numer\s+identyfikacji\s+podatkowej|"
    r"steuernummer|steuer[\s.\-]*nr\.?"
    r")\s*[:#\-]?\s*"
    r"([A-Z]{2}\s?[0-9A-Z][0-9A-Z\s./\-]{6,18}|\d{3}[-\s]?\d{3}[-\s]?\d{2}[-\s]?\d{2}|\d{10}|\d{2,3}/\d{3,4}/\d{4,5})"
)

_DE_VAT_PATTERN = re.compile(r"\b(DE\s?\d{9})\b", flags=re.I)
_EU_VAT_PATTERN = re.compile(r"\b([A-Z]{2}\s?\d{8,12})\b")
_PL_NIP_PATTERN = re.compile(r"\b(\d{3}[-\s]?\d{3}[-\s]?\d{2}[-\s]?\d{2}|\d{10})\b")
_DE_STEUER_NR_PATTERN = re.compile(r"\b(\d{2,3}/\d{3,4}/\d{4,5})\b")


def _coerce_date(value: Any) -> date | None:
    text_value = str(value or "").strip()
    if not text_value:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text_value, fmt).date()
        except Exception:
            continue
    try:
        return date.fromisoformat(text_value)
    except Exception:
        return None


def _clean_invoice_text(text: str | None) -> str:
    blob = str(text or "")
    blob = blob.replace("**", "")
    blob = re.sub(r"\r\n?", "\n", blob)
    return blob.strip()


def _load_invoice_nr_patterns(db: Session | None = None) -> list[re.Pattern[str]]:
    now = time.time()
    cached = list(_INVOICE_NR_PATTERN_CACHE.get("patterns") or [])
    loaded_at = float(_INVOICE_NR_PATTERN_CACHE.get("loaded_at") or 0.0)
    if cached and (now - loaded_at) <= BUZZWORD_CACHE_TTL_SECONDS:
        return cached
    raw_patterns: list[str] = []
    if db is not None:
        try:
            rows = db.execute(
                select(DocumentValueBuzzword.pattern)
                .where(
                    DocumentValueBuzzword.deleted_at.is_(None),
                    DocumentValueBuzzword.field_key == "invoice_nr",
                    DocumentValueBuzzword.is_active.is_(True),
                    DocumentValueBuzzword.is_regex.is_(True),
                )
                .order_by(DocumentValueBuzzword.priority.desc(), DocumentValueBuzzword.created_at.asc())
            ).scalars().all()
            raw_patterns = [str(x or "").strip() for x in rows if str(x or "").strip()]
        except Exception:
            raw_patterns = []
    merged: list[str] = []
    seen: set[str] = set()
    for pattern in [*raw_patterns, *_DEFAULT_INVOICE_NR_PATTERNS]:
        if pattern in seen:
            continue
        seen.add(pattern)
        merged.append(pattern)
    raw_patterns = merged
    if not raw_patterns:
        raw_patterns = list(_DEFAULT_INVOICE_NR_PATTERNS)
    compiled: list[re.Pattern[str]] = []
    for pattern in raw_patterns:
        try:
            compiled.append(re.compile(pattern, flags=re.I))
        except re.error:
            continue
    if not compiled:
        compiled = [re.compile(pattern, flags=re.I) for pattern in _DEFAULT_INVOICE_NR_PATTERNS]
    _INVOICE_NR_PATTERN_CACHE["patterns"] = compiled
    _INVOICE_NR_PATTERN_CACHE["loaded_at"] = now
    return compiled


def normalize_invoice_number_candidate(value: Any) -> str | None:
    candidate = str(value or "").strip()
    if not candidate:
        return None
    lowered = candidate.lower()
    if lowered in {"nummer", "nr", "no", "numer"}:
        return None
    if "nummer" in lowered:
        return None
    if not any(ch.isdigit() for ch in candidate):
        return None
    return candidate


def _invoice_nr_looks_like_phone(blob: str, match: re.Match[str], candidate: str) -> bool:
    if not re.fullmatch(r"\d{2,5}", candidate):
        return False
    window = blob[max(0, match.start() - 50) : min(len(blob), match.end() + 40)].lower()
    if re.search(r"\b(telefon|fax|tel\.|phone|email|www)\b", window):
        return True
    after = blob[match.end() : min(len(blob), match.end() + 25)]
    if re.match(r"\s*[–\-]\s*\d", after):
        return True
    return False


def _score_invoice_nr_candidate(blob: str, match: re.Match[str], candidate: str) -> int:
    if _invoice_nr_looks_like_phone(blob, match, candidate):
        return -1
    score = len(candidate) * 10
    if re.fullmatch(r"\d{4,8}", candidate):
        score += 50
    tail = blob[match.end() : match.end() + 120]
    if re.search(r"(?i),\s*den\s+\d{1,2}[./-]\d{1,2}[./-]\d{2,4}", tail):
        score += 200
    return score


def extract_invoice_number_hint(text: str | None, *, db: Session | None = None) -> str | None:
    blob = str(text or "").strip()
    if not blob:
        return None
    best_candidate: str | None = None
    best_score = -1
    for pattern in _load_invoice_nr_patterns(db):
        for match in pattern.finditer(blob):
            candidate = normalize_invoice_number_candidate(match.group(1) if match.groups() else match.group(0))
            if not candidate:
                continue
            score = _score_invoice_nr_candidate(blob, match, candidate)
            if score > best_score:
                best_score = score
                best_candidate = candidate
    standalone = re.search(
        r"(?i)\n(\d{4,6})\s*\n\s*[A-Za-zÄÖÜäöüß .-]{2,40},\s*den\s+\d{1,2}[./-]\d{1,2}[./-]\d{2,4}",
        blob,
    )
    if standalone:
        candidate = normalize_invoice_number_candidate(standalone.group(1))
        if candidate:
            score = _score_invoice_nr_candidate(blob, standalone, candidate) + 100
            if score > best_score:
                best_candidate = candidate
    return best_candidate


def extract_invoice_date_with_evidence(text: str | None) -> dict[str, Any]:
    """Rule-first invoice-date extraction with explainability payload."""
    blob = _clean_invoice_text(text)
    if not blob:
        return {
            "value": None,
            "reason_code": "invoice_date_missing_text",
            "source": "none",
            "confidence": 0.0,
            "ambiguous": False,
            "candidates": [],
        }

    candidates: list[tuple[int, int, date, str, str, str]] = []
    seen: set[tuple[int, int, str]] = set()

    def _append(priority: int, idx: int, raw: str, reason: str, source: str) -> None:
        parsed = _coerce_date(raw)
        if parsed is None:
            return
        if parsed.year < _INVOICE_DATE_MIN_YEAR:
            return
        if parsed > date.today().replace(day=1):
            today_plus = date.today()
            try:
                today_plus = today_plus.replace(day=min(28, today_plus.day)) + timedelta(days=7)
            except Exception:
                today_plus = date.today()
            if parsed > today_plus:
                return
        key = (priority, idx, parsed.isoformat())
        if key in seen:
            return
        seen.add(key)
        candidates.append((priority, idx, parsed, reason, source, raw))

    keyword_pattern = re.compile(
        r"(?i)(ausstellungsdatum|rechnungsdatum|invoice\s*date|data\s*wystawienia|wystawiono|datum)"
        r"\D{0,24}(\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{4}-\d{2}-\d{2})"
    )
    city_den_pattern = re.compile(
        r"(?i)[A-Za-zÄÖÜäöüß .-]{2,40},\s*den\s+(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})"
    )
    for match in city_den_pattern.finditer(blob):
        _append(350, int(match.start()), str(match.group(1) or ""), "invoice_date_city_den_match", "label")
    for match in keyword_pattern.finditer(blob):
        _append(300, int(match.start()), str(match.group(2) or ""), "invoice_date_label_match", "label")
    for pattern, reason, source in (
        (re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"), "invoice_date_header_match", "header"),
        (re.compile(r"\b(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})\b"), "invoice_date_header_match", "header"),
    ):
        for match in pattern.finditer(blob):
            idx = int(match.start())
            priority = 200 if idx <= 1200 else 100
            chosen_reason = reason if priority == 200 else "invoice_date_generic_match"
            chosen_source = source if priority == 200 else "generic"
            _append(priority, idx, str(match.group(1) or ""), chosen_reason, chosen_source)

    candidate_payloads = [
        {
            "value": entry[2].isoformat(),
            "source": entry[4],
            "raw": entry[5],
            "idx": entry[1],
            "priority": entry[0],
            "reason": entry[3],
        }
        for entry in candidates[:12]
    ]

    if not candidates:
        return {
            "value": None,
            "reason_code": "invoice_date_not_found",
            "source": "none",
            "confidence": 0.0,
            "ambiguous": False,
            "candidates": candidate_payloads,
        }

    by_priority: dict[int, list[tuple[int, int, date, str, str, str]]] = {}
    for entry in candidates:
        by_priority.setdefault(entry[0], []).append(entry)
    best_priority = max(by_priority.keys())
    best_entries = by_priority.get(best_priority, [])
    best_dates = sorted({entry[2] for entry in best_entries})
    if not best_dates:
        return {
            "value": None,
            "reason_code": "invoice_date_not_found",
            "source": "none",
            "confidence": 0.0,
            "ambiguous": False,
            "candidates": candidate_payloads,
        }
    chosen = best_dates[0]
    ambiguous = len(best_dates) > 1
    base_reason = best_entries[0][3] if best_entries else "invoice_date_generic_match"
    base_source = best_entries[0][4] if best_entries else "generic"
    reason = f"{base_reason}_ambiguous" if ambiguous else base_reason
    confidence = {
        350: 0.95,
        300: 0.92,
        200: 0.7,
        100: 0.4,
    }.get(best_priority, 0.3)
    if ambiguous:
        confidence = max(0.0, confidence - 0.25)
    return {
        "value": chosen.isoformat(),
        "reason_code": reason,
        "source": base_source,
        "confidence": confidence,
        "ambiguous": ambiguous,
        "candidates": candidate_payloads,
    }


def _normalize_tax_id_candidate(raw: str) -> str | None:
    candidate = re.sub(r"\s+", " ", str(raw or "").strip())
    if not candidate:
        return None
    compact = re.sub(r"[\s.\-]", "", candidate).upper()
    if len(compact) < 8:
        return None
    if re.fullmatch(r"\d{10}", compact):
        return compact
    if re.match(r"^[A-Z]{2}\d{8,12}$", compact):
        return compact[:2] + compact[2:]
    if re.match(r"^\d{2,3}/\d{3,4}/\d{4,5}$", candidate):
        return candidate
    if re.search(r"\d{8,14}", compact):
        return compact
    return None


def extract_tax_id_with_evidence(text: str | None) -> dict[str, Any]:
    """Rule-first tax-id extraction (USt-IdNr / VAT / NIP / Steuernummer)."""
    blob = _clean_invoice_text(text)
    if not blob:
        return {
            "value": None,
            "reason_code": "tax_id_missing_text",
            "source": "none",
            "confidence": 0.0,
            "ambiguous": False,
            "candidates": [],
        }

    candidates: list[tuple[int, int, str, str, str, str]] = []
    seen: set[tuple[int, int, str]] = set()

    def _append(priority: int, idx: int, raw: str, reason: str, source: str) -> None:
        normalized = _normalize_tax_id_candidate(raw)
        if normalized is None:
            return
        key = (priority, idx, normalized)
        if key in seen:
            return
        seen.add(key)
        candidates.append((priority, idx, normalized, reason, source, raw))

    for match in _TAX_ID_LABEL_PATTERN.finditer(blob):
        _append(300, int(match.start()), str(match.group(1) or ""), "tax_id_label_match", "label")
    for pattern, reason, source, priority in (
        (_DE_VAT_PATTERN, "tax_id_de_vat_match", "header", 220),
        (_EU_VAT_PATTERN, "tax_id_eu_vat_match", "header", 200),
        (_PL_NIP_PATTERN, "tax_id_pl_nip_match", "generic", 150),
        (_DE_STEUER_NR_PATTERN, "tax_id_de_steuernummer_match", "generic", 140),
    ):
        for match in pattern.finditer(blob):
            idx = int(match.start())
            ctx = blob[max(0, idx - 40) : min(len(blob), idx + 60)].lower()
            if pattern is _PL_NIP_PATTERN and not any(
                token in ctx for token in ("nip", "vat", "ust", "tax", "steuer", "podatk")
            ):
                if idx > 1200:
                    continue
            _append(priority, idx, str(match.group(1) or ""), reason, source)

    candidate_payloads = [
        {
            "value": entry[2],
            "source": entry[4],
            "raw": entry[5],
            "idx": entry[1],
            "priority": entry[0],
            "reason": entry[3],
        }
        for entry in candidates[:12]
    ]

    if not candidates:
        return {
            "value": None,
            "reason_code": "tax_id_not_found",
            "source": "none",
            "confidence": 0.0,
            "ambiguous": False,
            "candidates": candidate_payloads,
        }

    by_priority: dict[int, list[tuple[int, int, str, str, str, str]]] = {}
    for entry in candidates:
        by_priority.setdefault(entry[0], []).append(entry)
    best_priority = max(by_priority.keys())
    best_entries = by_priority.get(best_priority, [])
    best_values = sorted({entry[2] for entry in best_entries})
    if not best_values:
        return {
            "value": None,
            "reason_code": "tax_id_not_found",
            "source": "none",
            "confidence": 0.0,
            "ambiguous": False,
            "candidates": candidate_payloads,
        }
    chosen = best_values[0]
    ambiguous = len(best_values) > 1
    base_reason = best_entries[0][3] if best_entries else "tax_id_generic_match"
    base_source = best_entries[0][4] if best_entries else "generic"
    reason = f"{base_reason}_ambiguous" if ambiguous else base_reason
    confidence = {
        300: 0.9,
        220: 0.82,
        200: 0.72,
        150: 0.45,
        140: 0.4,
    }.get(best_priority, 0.35)
    if ambiguous:
        confidence = max(0.0, confidence - 0.2)
    return {
        "value": chosen,
        "reason_code": reason,
        "source": base_source,
        "confidence": confidence,
        "ambiguous": ambiguous,
        "candidates": candidate_payloads,
    }


def _detect_label_near(text: str, labels: tuple[str, ...]) -> tuple[str, str] | None:
    """Return (label, snippet_after_label) of the first label found, lowercased."""
    lower = text.lower()
    for label in labels:
        idx = lower.find(label)
        if idx >= 0:
            return (label, text[idx : idx + len(label) + 80])
    return None


def _build_invoice_input_context(ctx: InputContext) -> InvoiceInputContext:
    extracted = dict(ctx.extracted_features or {})
    invoice_text_de = ctx.text_german or extracted.get("invoice_text_german") or ""
    invoice_text_orig = ctx.text_original or extracted.get("invoices_text_original") or ""
    return InvoiceInputContext(
        sender_email=ctx.sender_email or extracted.get("sender_email") or "",
        sender_name=extracted.get("sender_name") or "",
        recipient_email=ctx.recipient_email or extracted.get("recipient_email") or "",
        invoices_text_original=invoice_text_orig,
        invoice_text_german=invoice_text_de,
        ocr_text=extracted.get("ocr_text") or "",
        attachment_name=ctx.attachment_filename or "",
        existing_invoice_metadata=extracted.get("existing_invoice_metadata") or {},
        prematch_entity_kind=ctx.prematch_entity_kind or "",
        prematch_entity_id=ctx.prematch_entity_id or "",
    )


_PL_COUNTRY_TOKENS = frozenset({"polen", "poland", "pl", "polska"})
_PL_INVOICE_TEXT_SIGNALS = (
    "faktura",
    "kwota do zaplaty",
    "kwota do zapłaty",
    "do zaplaty",
    "nip",
    "zloty",
    "złoty",
)
_PL_POSTAL_PATTERN = re.compile(r"\b\d{2}-\d{3}\b")


def _normalize_country_token(value: str | None) -> str:
    return re.sub(r"[^a-z]+", "", str(value or "").strip().lower())


def _is_poland_country(value: str | None) -> bool:
    token = _normalize_country_token(value)
    if not token:
        return False
    return token in _PL_COUNTRY_TOKENS or token.startswith("pol")


def _text_has_both_eur_and_pln(text: str | None) -> bool:
    blob = _clean_invoice_text(text)
    if not blob:
        return False
    low = blob.lower()
    has_pln = bool(re.search(r"(\bpln\b|zł|\bzl\b|zloty|złoty)", low))
    has_eur = bool(re.search(r"(€|\beur\b)", low))
    return has_pln and has_eur


_GOFIN_MARKERS = ("gofin", "druki gofin", "gofin.pl")
_EUR_RATE_CONTEXT = (
    "kurs",
    "nbp",
    "wg kursu",
    "według kursu",
    "wedlug kursu",
    "exchange rate",
    "1 eur",
    "eur =",
    "tabela kursów",
    "tabela kursow",
    "przelicznik",
)


def _is_pln_primary_gofin(text: str | None) -> bool:
    """PLN-primary GOFIN invoice: PLN totals, EUR present only as an exchange-rate reference.

    GOFIN (Polish) forms frequently print an EUR/NBP exchange-rate note next to PLN totals. The
    generic ``EUR wins on dual currency`` rule then mis-fills PLN amounts as EUR. Treat the doc as
    PLN when it is a GOFIN form with PLN totals and EUR appears ONLY in rate context (no
    EUR-denominated total/amount column).
    """
    blob = _clean_invoice_text(text)
    if not blob:
        return False
    low = blob.lower()
    if not any(marker in low for marker in _GOFIN_MARKERS):
        return False
    has_pln = bool(re.search(r"(\bpln\b|zł|\bzl\b|zloty|złoty)", low))
    if not has_pln:
        return False
    has_eur = bool(re.search(r"(€|\beur\b)", low))
    if not has_eur:
        return True
    eur_is_rate_only = any(ctx in low for ctx in _EUR_RATE_CONTEXT)
    eur_total = bool(
        re.search(r"(brutto|do zap|razem|suma|total|kwota|amount due)[^\n]{0,40}(€|\beur\b)", low)
        or re.search(r"(€|\beur\b)[^\n]{0,20}(brutto|razem|do zap|suma|total)", low)
    )
    return eur_is_rate_only and not eur_total


def _text_has_pln_total_without_eur(text: str | None) -> bool:
    blob = _clean_invoice_text(text)
    if not blob:
        return False
    low = blob.lower()
    has_pln = bool(re.search(r"(\bpln\b|zł|\bzl\b|zloty|złoty)", low))
    has_eur_total = bool(re.search(r"(€|\beur\b)", low)) and bool(
        re.search(r"(brutto|gesamt|summe|total|kwota|do zaplaty|amount due)", low)
    )
    if not has_pln or has_eur_total:
        return False
    polish_signals = any(token in low for token in _PL_INVOICE_TEXT_SIGNALS)
    polish_signals = polish_signals or bool(_PL_POSTAL_PATTERN.search(blob))
    return polish_signals


def resolve_invoice_currency(
    *,
    entity_kind: str | None,
    sender_country: str | None,
    mandant_country: str | None,
    text: str | None,
) -> dict[str, Any]:
    """Deterministic invoice currency resolver (no LLM)."""
    # PLN-primary GOFIN forms list an EUR/NBP exchange rate alongside PLN totals; PLN is the
    # actual invoice currency, so it must win before the generic dual-currency EUR rule.
    if _is_pln_primary_gofin(text):
        return {
            "currency": "PLN",
            "reason": "pln_primary_gofin",
            "confidence": 0.9,
        }
    if _text_has_both_eur_and_pln(text):
        return {
            "currency": "EUR",
            "reason": "dual_currency_eur_wins",
            "confidence": 0.95,
        }
    kind = str(entity_kind or "").strip().lower()
    sender_pl = _is_poland_country(sender_country)
    mandant_pl = _is_poland_country(mandant_country)
    text_pln_domestic = _text_has_pln_total_without_eur(text)

    # PL corridor: only prefer PLN when the document actually totals in PLN.
    if sender_pl and mandant_pl and text_pln_domestic:
        return {
            "currency": "PLN",
            "reason": "pl_corridor_text_pln_total",
            "confidence": 0.88,
        }
    if text_pln_domestic and not _text_has_both_eur_and_pln(text):
        return {
            "currency": "PLN",
            "reason": "text_pln_domestic",
            "confidence": 0.78,
        }
    return {
        "currency": "EUR",
        "reason": "default_eur",
        "confidence": 0.85,
    }


def extract_invoice_amount_breakdown(
    text: str | None,
    *,
    preferred_currency: str | None = None,
    db: Session | None = None,
) -> dict[str, Any]:
    """Invoice amount breakdown (net/vat/gross) — domain entry point for invoice_bool."""
    blob = _clean_invoice_text(text)
    if not blob:
        return {"gross": None, "net": None, "vat": None, "tax_exchange": True}
    return _extract_invoice_amount_breakdown_raw(
        blob,
        preferred_currency=preferred_currency,
        db=db,
    )


def extract_best_invoice_amount(text: str | None, *, db: Session | None = None) -> str | None:
    blob = _clean_invoice_text(text)
    if not blob:
        return None
    return _extract_best_invoice_amount_raw(blob, db=db)


def extract_total_for_currency(text: str | None, currency: str, *, db: Session | None = None) -> str | None:
    blob = _clean_invoice_text(text)
    if not blob:
        return None
    return _extract_total_for_currency_raw(blob, currency, db=db)


def _quantize_amount_detail(
    gross: Decimal | None,
    net: Decimal | None,
    vat: Decimal | None,
) -> str | None:
    parts = []
    for label, value in (("g", gross), ("n", net), ("v", vat)):
        if value is None:
            continue
        parts.append(f"{label}={value.quantize(Decimal('0.01'))}")
    return "/".join(parts) if parts else None


def _amounts_consistent(
    gross: Decimal | None,
    net: Decimal | None,
    vat: Decimal | None,
    *,
    tax_exchange: bool = False,
    vat_percent: Decimal | None = None,
) -> tuple[bool, str, float]:
    if gross is None:
        return False, "amount_gross_missing", 0.0
    if tax_exchange or vat is None or vat == Decimal("0"):
        if net is None:
            return True, "amount_reverse_charge_gross_only", 0.75
        if abs(gross - net) <= Decimal("0.03"):
            return True, "amount_reverse_charge_net_equals_gross", 0.85
        return False, "amount_reverse_charge_net_mismatch", 0.2
    if net is None or vat is None:
        return False, "amount_breakdown_incomplete", 0.0
    expected = (net + vat).quantize(Decimal("0.01"))
    gross_ok = abs(expected - gross) <= Decimal("0.05")
    rate_ok = True
    if vat_percent is not None and net > Decimal("0"):
        expected_vat = (net * vat_percent / Decimal("100")).quantize(Decimal("0.01"))
        rate_ok = abs(expected_vat - vat) <= Decimal("0.05")
    if gross_ok and rate_ok:
        return True, "amount_net_vat_gross_consistent", 0.92
    if gross_ok:
        return True, "amount_printed_net_vat_gross", 0.88
    if rate_ok and vat_percent is not None:
        return True, "amount_printed_vat_rate_consistent", 0.84
    return False, "amount_net_vat_gross_mismatch", 0.15


def detect_invoice_correction(
    *,
    subject: str | None = None,
    filename: str | None = None,
    text: str | None = None,
) -> tuple[bool, list[str]]:
    blob = " ".join([subject or "", filename or "", text or ""]).lower()
    hits = [term for term in _CORRECTION_TERMS if term in blob]
    return bool(hits), hits


def evaluate(ctx: InputContext, *, db: Session | None = None) -> Decision:
    decision = Decision(doc_type_code=ctx.doc_type_code or "invoice")
    text = (ctx.text_german or ctx.text_original or "")
    has_text = bool(text.strip())
    decision.add_node(
        name="text_available",
        value=has_text,
        reason_code="text_available_ok" if has_text else "text_missing",
        confidence=1.0 if has_text else 0.0,
    )

    features = dict(ctx.extracted_features or {})
    subject_hint = str(features.get("subject_hint") or "").strip() or None
    is_correction, correction_hits = detect_invoice_correction(
        subject=subject_hint,
        filename=ctx.attachment_filename,
        text=text,
    )
    decision.add_node(
        name="invoice_correction_detected",
        value=is_correction,
        reason_code="invoice_correction_match" if is_correction else "invoice_correction_absent",
        confidence=0.9 if is_correction else 0.0,
        detail=",".join(correction_hits[:4]) if correction_hits else None,
    )
    if is_correction:
        decision.accepted_fields["is_correction"] = True

    invoice_nr_extracted = extract_invoice_number_hint(text, db=None) if has_text else None
    date_evidence = extract_invoice_date_with_evidence(text) if has_text else {}
    tax_evidence = extract_tax_id_with_evidence(text) if has_text else {}

    invoice_no_hit = _detect_label_near(text, _INVOICE_NO_LABELS)
    invoice_no_detected = bool(invoice_no_hit or invoice_nr_extracted)
    decision.add_node(
        name="invoice_no_detected",
        value=invoice_no_detected,
        reason_code=(
            "invoice_no_value_match"
            if invoice_nr_extracted
            else ("invoice_no_label_match" if invoice_no_hit else "invoice_no_label_missing")
        ),
        confidence=0.9 if invoice_nr_extracted else (0.7 if invoice_no_hit else 0.0),
        detail=invoice_nr_extracted or (invoice_no_hit[0] if invoice_no_hit else None),
    )

    invoice_date_label_hit = _detect_label_near(text, _INVOICE_DATE_LABELS)
    invoice_date_pattern_hit = any(p.search(text) for p in _INVOICE_DATE_PATTERNS)
    invoice_date_extracted = date_evidence.get("value")
    invoice_date_detected = bool(invoice_date_label_hit or invoice_date_pattern_hit or invoice_date_extracted)
    decision.add_node(
        name="invoice_date_detected",
        value=invoice_date_detected,
        reason_code=(
            str(date_evidence.get("reason_code") or "invoice_date_value_match")
            if invoice_date_extracted
            else (
                "invoice_date_label_match"
                if invoice_date_label_hit
                else ("invoice_date_header_match" if invoice_date_pattern_hit else "invoice_date_missing")
            )
        ),
        confidence=float(date_evidence.get("confidence") or 0.0)
        if invoice_date_extracted
        else (0.85 if invoice_date_label_hit else (0.5 if invoice_date_pattern_hit else 0.0)),
        detail=invoice_date_extracted or ((invoice_date_label_hit or ("pattern_only", None))[0] if invoice_date_detected else None),
    )

    policy_input = _build_invoice_input_context(ctx)
    extracted_features = dict(ctx.extracted_features or {})
    proposals = InvoiceProposalSet(
        deterministic=dict(extracted_features.get("deterministic_proposal") or {}),
        learned=dict(extracted_features.get("learned_proposal") or {}),
        typed_llm=dict(extracted_features.get("typed_llm_proposal") or {}),
        llm=dict(extracted_features.get("llm_proposal") or {}),
    )
    contract = evaluate_policy(context=policy_input, proposals=proposals)

    decision.accepted_fields.update(dict(contract.accepted_fields or {}))
    decision.rejected_fields.update(dict(contract.rejected_fields or {}))
    decision.rejection_reasons.update({k: list(v) for k, v in (contract.rejection_reasons or {}).items()})
    decision.blocking_reasons.extend(list(contract.blocking_reasons or []))
    decision.validation_flags.extend(list(contract.validation_flags or []))
    decision.required_missing.extend(list(contract.required_missing or []))

    if invoice_nr_extracted and not str(decision.accepted_fields.get("invoice_nr") or "").strip():
        decision.accepted_fields["invoice_nr"] = invoice_nr_extracted
    if invoice_date_extracted and not decision.accepted_fields.get("invoice_date"):
        decision.accepted_fields["invoice_date"] = invoice_date_extracted
    tax_id_extracted = tax_evidence.get("value")
    if tax_id_extracted and not str(decision.accepted_fields.get("tax_id") or "").strip():
        decision.accepted_fields["tax_id"] = tax_id_extracted

    extracted = dict(ctx.extracted_features or {})
    currency_decision = resolve_invoice_currency(
        entity_kind=ctx.prematch_entity_kind,
        sender_country=extracted.get("sender_country") or decision.accepted_fields.get("sender_country"),
        mandant_country=extracted.get("recipient_country") or decision.accepted_fields.get("recipient_country"),
        text=text,
    )
    currency_value = str(currency_decision.get("currency") or "EUR").upper()
    decision.accepted_fields["currency"] = currency_value
    decision.add_node(
        name="currency_normalized",
        value=currency_value in {"EUR", "PLN"},
        reason_code=str(currency_decision.get("reason") or "currency_default"),
        confidence=float(currency_decision.get("confidence") or 0.0),
        detail=currency_value,
    )

    preferred_currency = currency_value.lower() if currency_value == "PLN" else None
    amount_breakdown = (
        extract_invoice_amount_breakdown(text, preferred_currency=preferred_currency, db=db)
        if has_text
        else {}
    )
    amount_field_map = {
        "gross": "value_gross_euro",
        "net": "value_net_euro",
        "vat": "value_vat_euro",
        "vat_percent": "value_vat_percent",
    }
    for breakdown_key, field_key in amount_field_map.items():
        value = amount_breakdown.get(breakdown_key)
        if value is not None and str(value).strip() != "":
            decision.accepted_fields[field_key] = value
    if amount_breakdown.get("tax_exchange") is not None:
        decision.accepted_fields["tax_exchange"] = bool(amount_breakdown.get("tax_exchange"))

    from app.services.invoice_amount_extract import reconcile_invoice_amount_fields

    reconciled_amounts = reconcile_invoice_amount_fields(
        {key: decision.accepted_fields.get(key) for key in amount_field_map.values()}
        | {"tax_exchange": decision.accepted_fields.get("tax_exchange"), "currency": currency_value},
        currency=currency_value,
        text=text,
    )
    for field_key in amount_field_map.values():
        if reconciled_amounts.get(field_key) is not None:
            decision.accepted_fields[field_key] = reconciled_amounts.get(field_key)
    if reconciled_amounts.get("tax_exchange") is not None:
        decision.accepted_fields["tax_exchange"] = bool(reconciled_amounts.get("tax_exchange"))

    gross_dec = parse_money_decimal(decision.accepted_fields.get("value_gross_euro"))
    net_dec = parse_money_decimal(decision.accepted_fields.get("value_net_euro"))
    vat_dec = parse_money_decimal(decision.accepted_fields.get("value_vat_euro"))
    vat_pct_dec = parse_money_decimal(decision.accepted_fields.get("value_vat_percent"))
    tax_exchange = bool(decision.accepted_fields.get("tax_exchange"))
    amounts_ok, amounts_reason, amounts_conf = _amounts_consistent(
        gross_dec,
        net_dec,
        vat_dec,
        tax_exchange=tax_exchange,
        vat_percent=vat_pct_dec,
    )
    decision.add_node(
        name="amounts_consistent_net_vat_gross",
        value=amounts_ok,
        reason_code=amounts_reason,
        confidence=amounts_conf,
        detail=_quantize_amount_detail(gross_dec, net_dec, vat_dec),
    )
    if not amounts_ok and gross_dec is None:
        if "value_gross_euro" not in decision.required_missing:
            decision.required_missing.append("value_gross_euro")

    decision.add_node(
        name="policy_engine_evaluated",
        value=True,
        reason_code="invoice_policy_engine_v1",
        confidence=1.0,
        detail=str(contract.policy_version) if getattr(contract, "policy_version", None) else None,
    )

    invoice_no_value = str(decision.accepted_fields.get("invoice_nr") or "").strip()
    invoice_date_value: Any = decision.accepted_fields.get("invoice_date")
    decision.add_node(
        name="invoice_no_confident",
        value=bool(invoice_no_value),
        reason_code="invoice_no_value_present" if invoice_no_value else "invoice_no_value_missing",
        confidence=0.9 if invoice_no_value else 0.0,
    )
    decision.add_node(
        name="invoice_date_confident",
        value=bool(invoice_date_value),
        reason_code="invoice_date_value_present" if invoice_date_value else "invoice_date_value_missing",
        confidence=0.9 if invoice_date_value else 0.0,
    )

    return decision


def _normalize_name_token(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").strip().lower())


def _looks_person_name_line(value: str | None) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    if any(ch.isdigit() for ch in text):
        return False
    parts = [p for p in re.split(r"\s+", text) if p]
    if len(parts) < 1 or len(parts) > 4:
        return False
    blocked = ("gmbh", "sp.", "spolka", "ug", "ag", "service", "anlagenservice", "firma", "steuer", "rechnung")
    low = text.lower()
    if any(token in low for token in blocked):
        return False
    return True


def _pick_mandant_contact(contacts: list[Any]) -> Any | None:
    if not contacts:
        return None
    for contact in contacts:
        position = str(getattr(contact, "position", None) or "").strip().lower()
        if "ansprechpartner" in position:
            return contact
    if len(contacts) == 1:
        return contacts[0]
    return sorted(
        contacts,
        key=lambda row: str(getattr(row, "last_name", None) or "").strip().lower(),
    )[0]


_COMPANY_TOKEN_STOP = frozenset(
    {
        "spolka",
        "ograniczona",
        "odpowiedzialnoscia",
        "ograniczoną",
        "odpowiedzialnością",
        "gmbh",
        "anlagenservice",
        "anlegenservice",
        "anladenservice",   # Tippfehler-Variante — Ryzinski-Rechnungen
        "sp",
        "z",
        "oo",
        "und",
        "the",
        "firma",
        "spółka",
        # Ländernamen (DE/PL) stören Token-Matching für Firmennamen
        "niemcy",           # Polnisch für "Deutschland"
        "niemiec",
        "deutschland",
        "polska",
        "poland",
        # Steuer-Zusätze die neben Firmenname stehen können
        "nip",
        "steuernummer",
        "regon",
    }
)


def _company_match_tokens(value: str | None) -> set[str]:
    tokens = re.split(r"[^a-z0-9]+", str(value or "").strip().lower())
    return {t for t in tokens if len(t) >= 3 and t not in _COMPANY_TOKEN_STOP}


def _mandant_compatible_with_ocr(mandant: Any, ocr_company: str | None) -> bool:
    ocr = str(ocr_company or "").strip()
    if not ocr:
        return True
    mandant_norm = _normalize_name_token(mandant.company_name)
    ocr_norm = _normalize_name_token(ocr)
    if mandant_norm and ocr_norm and (mandant_norm in ocr_norm or ocr_norm in mandant_norm):
        return True
    overlap = _company_match_tokens(mandant.company_name) & _company_match_tokens(ocr)
    return len(overlap) >= 1


def mandant_recipient_db_fields(mandant: Any) -> dict[str, Any]:
    return {
        "recipient_company": mandant.company_name,
        "recipient_street": mandant.street,
        "recipient_hausnr": mandant.house_number,
        "recipient_plz": mandant.postal_code,
        "recipient_city": mandant.city,
        "recipient_country": mandant.country or "Deutschland",
    }


def find_best_mandant_by_invoice_text(
    db: Session,
    *,
    invoice_text: str,
    ocr_party: dict[str, Any] | None = None,
) -> tuple[Any | None, dict[str, Any]]:
    """Score mandants against invoice document text only (never mailbox/recipient email)."""
    from app.models.mandant import Mandant
    from app.models.mandant_contact import MandantContact

    ocr_party = dict(ocr_party or {})
    ocr_company_raw = str(ocr_party.get("recipient_company") or "").strip()
    if looks_like_recipient_label_garbage(ocr_company_raw):
        ocr_party["recipient_company"] = None
    mandants = db.execute(select(Mandant).where(Mandant.deleted_at.is_(None))).scalars().all()
    if not mandants:
        return None, {"score": 0, "reasons": [], "validated": False}
    contacts = db.execute(select(MandantContact).where(MandantContact.deleted_at.is_(None))).scalars().all()
    contacts_by_mandant: dict[str, list[MandantContact]] = {}
    for contact in contacts:
        mid = str(contact.mandant_id or "").strip()
        if mid:
            contacts_by_mandant.setdefault(mid, []).append(contact)

    text_blob = str(invoice_text or "").strip()
    blob_norm = _normalize_name_token(text_blob)
    if not blob_norm:
        return None, {"score": 0, "reasons": [], "validated": False}

    ocr_company = str(ocr_party.get("recipient_company") or "").strip()
    recipient_company_norm = _normalize_name_token(ocr_company)
    recipient_name_norm = _normalize_name_token(ocr_party.get("recipient_name"))
    recipient_first_norm = _normalize_name_token(ocr_party.get("recipient_firstname"))

    # Token-Menge des Dokumenttexts für Token-Overlap-Matching
    _blob_tokens: set[str] = set(re.findall(r'[a-z0-9]{3,}', blob_norm))

    candidates: list[tuple[Any, int, bool, list[str]]] = []
    for mandant in mandants:
        score = 0
        anchor = False
        reasons: list[str] = []
        company_norm = _normalize_name_token(mandant.company_name)
        if company_norm and company_norm in blob_norm:
            score += 5
            anchor = True
            reasons.append("company_in_invoice_text")
        elif company_norm and not anchor:
            # Token-Overlap-Fallback: Firmenname-Tokens im Blob gefunden
            # (deckt abgekürzte Firmennamen ab, z.B. "ASKB ANLAGENSERVICE" vs.
            # DB-Eintrag "ASKB Anlagenservice Kai Bischoff GmbH & Co. KG")
            company_tokens = _company_match_tokens(mandant.company_name)
            if company_tokens and len(company_tokens & _blob_tokens) >= max(
                1, int(len(company_tokens) * 0.5)
            ):
                score += 4
                anchor = True
                reasons.append("company_token_overlap")
            elif company_tokens and not anchor:
                # Substring-Fallback: kurze/einzigartige Token wie "iasp", "askb" als
                # Teilstring im blob_norm suchen (blob_norm ist ohne Whitespace).
                # Nur wenn min. ein Adress-Signal (PLZ oder Straße) vorhanden, um
                # Fehlmatcher auf ähnlichen Kurznamen zu vermeiden.
                plz_check = str(mandant.postal_code or "").replace("-", "").strip()
                addr_hit = bool(plz_check and plz_check in blob_norm)
                if addr_hit:
                    for tok in sorted(company_tokens):
                        if len(tok) >= 4 and tok in blob_norm:
                            score += 3
                            anchor = True
                            reasons.append("company_token_substring")
                            break
        if company_norm and recipient_company_norm and company_norm == recipient_company_norm:
            score += 4
            anchor = True
            reasons.append("ocr_recipient_company_exact")
        street_norm = _normalize_name_token(mandant.street)
        if street_norm and street_norm in blob_norm:
            score += 2
            anchor = True
            reasons.append("street_in_invoice_text")
        plz = str(mandant.postal_code or "").strip()
        if plz and _normalize_name_token(plz) in blob_norm:
            score += 2
            anchor = True
            reasons.append("postal_code_in_invoice_text")
        city_norm = _normalize_name_token(mandant.city)
        if city_norm and city_norm in blob_norm:
            score += 1
            reasons.append("city_in_invoice_text")

        for contact in contacts_by_mandant.get(str(mandant.id), []):
            first_norm = _normalize_name_token(contact.first_name)
            last_norm = _normalize_name_token(contact.last_name)
            full_norm = f"{first_norm}{last_norm}" if first_norm and last_norm else ""
            if full_norm and full_norm in blob_norm:
                score += 2
                anchor = True
                reasons.append("contact_name_in_invoice_text")
                break
            if last_norm and last_norm in blob_norm and recipient_name_norm == last_norm:
                score += 2
                reasons.append("contact_last_name_in_invoice_text")
                break

        if not anchor or score < 4:
            continue
        candidates.append((mandant, score, anchor, reasons))

    if not candidates:
        return None, {"score": 0, "reasons": ["no_mandant_text_match"], "validated": False}

    _IASP_MANDANT_UUID = "15892c45-3e64-4cc5-8f02-fb459892eccb"

    candidates = [
        c for c in candidates
        if str(c[0].id) != _IASP_MANDANT_UUID
        and "iasp" not in (c[0].company_name or "").lower()
    ]
    if not candidates:
        return None, {"score": 0, "reasons": ["mandant_blocked_iasp"], "validated": False}

    candidates.sort(key=lambda row: (-row[1], -len(row[3]), str(row[0].company_name or "")))
    best_mandant, best_score, _, best_reasons = candidates[0]
    meta: dict[str, Any] = {
        "score": best_score,
        "reasons": best_reasons,
        "validated": True,
        "source": "invoice_text_db_match",
    }
    if len(candidates) > 1 and candidates[1][1] == best_score:
        meta["ambiguous"] = True
        meta["runner_up"] = str(candidates[1][0].company_name or "")
    return best_mandant, meta


def resolve_validated_mandant_recipient(
    db: Session,
    *,
    invoice_text: str,
    ocr_party: dict[str, Any] | None = None,
) -> tuple[Any | None, dict[str, Any], dict[str, Any]]:
    """Validate mandant via invoice text, then return recipient fields from DB master."""
    mandant, meta = find_best_mandant_by_invoice_text(db, invoice_text=invoice_text, ocr_party=ocr_party)
    if mandant is None:
        return None, {}, meta
    return mandant, mandant_recipient_db_fields(mandant), meta


def contractor_sender_db_fields(contractor: Any) -> dict[str, Any]:
    return {
        "sender_name": contractor.contractor_name,
        "sender_firstname": contractor.contractor_first_name,
        "sender_company": contractor.contractor_company or contractor.contractor_name,
        "sender_street": contractor.contractor_street,
        "sender_hausnr": contractor.contractor_house_number,
        "sender_plz": contractor.contractor_postal_code,
        "sender_city": contractor.contractor_city,
        "sender_country": contractor.contractor_country or "Polen",
        "sender_email": contractor.contractor_email,
    }


def _contractor_name_tokens_from_filename(filename_hint: str | None) -> tuple[str | None, str | None]:
    stem = str(filename_hint or "").rsplit(".", 1)[0]
    parts = [p for p in stem.replace("-", "_").split("_") if p]
    if len(parts) < 2:
        return None, None
    first = parts[0].strip()
    last = parts[1].strip()
    if first.upper() in {"RG", "NR", "FV", "FS", "FR"}:
        return None, None
    return last, first


def find_best_contractor_by_invoice_text(
    db: Session,
    *,
    invoice_text: str,
    ocr_party: dict[str, Any] | None = None,
    filename_hint: str | None = None,
) -> tuple[Any | None, dict[str, Any]]:
    from app.models.contractor import Contractor

    ocr_party = dict(ocr_party or {})
    seller_blob = " ".join(
        filter(
            None,
            [
                str(ocr_party.get("sender_company") or ""),
                str(ocr_party.get("sender_name") or ""),
                str(ocr_party.get("sender_firstname") or ""),
            ],
        )
    ).lower()
    if not seller_blob.strip() and filename_hint:
        last, first = _contractor_name_tokens_from_filename(filename_hint)
        if last and first:
            seller_blob = f"{first} {last}".lower()
    blob_norm = _normalize_name_token(invoice_text)
    if not seller_blob.strip() and not blob_norm:
        return None, {"score": 0, "reasons": [], "validated": False}

    contractors = db.execute(select(Contractor).where(Contractor.deleted_at.is_(None))).scalars().all()
    best: Any | None = None
    best_score = 0
    best_reasons: list[str] = []
    file_last, file_first = _contractor_name_tokens_from_filename(filename_hint)

    for contractor in contractors:
        score = 0
        reasons: list[str] = []
        name = str(contractor.contractor_name or "").strip()
        first = str(contractor.contractor_first_name or "").strip()
        name_norm = _normalize_name_token(name)
        first_norm = _normalize_name_token(first)
        if name_norm and name_norm in _normalize_name_token(seller_blob):
            score += 5
            reasons.append("sender_company_in_party")
        if name.lower() in seller_blob:
            score += 4
            reasons.append("sender_name_in_party")
        if name_norm and blob_norm and name_norm in blob_norm:
            score += 4
            reasons.append("contractor_name_in_invoice_text")
        if first_norm and first_norm in blob_norm:
            score += 2
            reasons.append("contractor_first_name_in_text")
        if file_last and file_first and name.lower() == file_last.lower() and first.lower() == file_first.lower():
            score += 8
            reasons.append("filename_exact_match")
        nip = str(contractor.contractor_tax_id_pl_nip or "").strip()
        if nip and nip.replace("-", "") in invoice_text.replace("-", ""):
            score += 10
            reasons.append("nip_in_invoice_text")
        if score > best_score:
            best_score = score
            best = contractor
            best_reasons = reasons

    if not best or best_score < 4:
        return None, {"score": best_score, "reasons": best_reasons, "validated": False}
    return best, {"score": best_score, "reasons": best_reasons, "validated": True}


def resolve_validated_contractor_sender(
    db: Session,
    *,
    invoice_text: str,
    ocr_party: dict[str, Any] | None = None,
    filename_hint: str | None = None,
) -> tuple[Any | None, dict[str, Any], dict[str, Any]]:
    contractor, meta = find_best_contractor_by_invoice_text(
        db,
        invoice_text=invoice_text,
        ocr_party=ocr_party,
        filename_hint=filename_hint,
    )
    if contractor is None:
        return None, {}, meta
    sender_db = contractor_sender_db_fields(contractor)
    sender_db, flags = validate_party_fields_against_text(sender_db, invoice_text, role="sender")
    meta = dict(meta)
    meta["validation_flags"] = flags
    return contractor, sender_db, meta


def mandant_sender_db_fields(mandant: Any) -> dict[str, Any]:
    return {
        "sender_company": mandant.company_name,
        "sender_street": mandant.street,
        "sender_hausnr": mandant.house_number,
        "sender_plz": mandant.postal_code,
        "sender_city": mandant.city,
        "sender_country": mandant.country or "Deutschland",
    }


def customer_recipient_db_fields(customer: Any) -> dict[str, Any]:
    return {
        "recipient_company": customer.company_name,
        "recipient_street": customer.street,
        "recipient_hausnr": customer.house_number,
        "recipient_plz": customer.postal_code,
        "recipient_city": customer.city,
        "recipient_country": customer.country or "Deutschland",
    }


def _party_field_has_value(value: Any) -> bool:
    if value is None:
        return False
    return bool(str(value).strip())


def _party_fields_have_meaningful_data(fields: dict[str, Any] | None, *, role: str) -> bool:
    """True when at least one display-relevant party field is non-empty."""
    party = dict(fields or {})
    prefix = "sender_" if str(role or "").strip().lower() == "sender" else "recipient_"
    if _party_field_has_value(party.get(f"{prefix}company")):
        return True
    if _party_field_has_value(party.get(f"{prefix}name")):
        return True
    if _party_field_has_value(party.get(f"{prefix}email")):
        return True
    if _party_field_has_value(party.get(f"{prefix}street")) and _party_field_has_value(party.get(f"{prefix}plz")):
        return True
    if _party_field_has_value(party.get(f"{prefix}plz")) and _party_field_has_value(party.get(f"{prefix}city")):
        return True
    return False


def _merge_empty_party_fields(
    base: dict[str, Any] | None,
    supplement: dict[str, Any] | None,
    *,
    role: str,
) -> dict[str, Any]:
    """Fill empty role-prefixed keys in base from supplement (buzzword OCR / text match)."""
    out = dict(base or {})
    prefix = "sender_" if str(role or "").strip().lower() == "sender" else "recipient_"
    for key, value in dict(supplement or {}).items():
        if not str(key).startswith(prefix):
            continue
        if _party_field_has_value(out.get(key)):
            continue
        if _party_field_has_value(value):
            out[key] = value
    return out


def _enrich_recipient_after_db_match(
    db: Session,
    *,
    mandant: Any | None,
    recipient_db: dict[str, Any],
    meta: dict[str, Any],
    invoice_text: str,
    ocr_party: dict[str, Any] | None,
) -> tuple[Any | None, dict[str, Any], dict[str, Any]]:
    """When mandant matched from DB/email but recipient columns are empty, enrich from buzzwords/text."""
    ocr = dict(ocr_party or {})
    enriched = _merge_empty_party_fields(recipient_db, ocr, role="recipient")
    out_meta = dict(meta)
    if enriched != recipient_db:
        out_meta["buzzword_ocr_enriched"] = True
    if _party_fields_have_meaningful_data(enriched, role="recipient"):
        return mandant, enriched, out_meta

    text_mandant, text_recipient, text_meta = resolve_validated_mandant_recipient(
        db,
        invoice_text=invoice_text,
        ocr_party=ocr,
    )
    if text_mandant is None:
        return mandant, enriched, out_meta
    if mandant is not None and str(text_mandant.id) != str(mandant.id):
        out_meta["text_match_skipped_mandant_lock"] = str(text_mandant.id)
        enriched = _merge_empty_party_fields(enriched, text_recipient, role="recipient")
        return mandant, enriched, out_meta
    resolved_mandant = mandant or text_mandant
    enriched = _merge_empty_party_fields(enriched, text_recipient, role="recipient")
    out_meta = {**out_meta, **text_meta, "enriched_from": "invoice_text_buzzword"}
    return resolved_mandant, enriched, out_meta


def _enrich_sender_after_db_match(
    db: Session,
    *,
    entity_kind: str,
    locked_entity_id: str | None,
    sender_fields: dict[str, Any],
    match_meta: dict[str, Any],
    invoice_text: str,
    ocr_party: dict[str, Any] | None,
    filename_hint: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """When sender entity matched from DB but columns are empty, enrich from buzzwords/text."""
    ocr = dict(ocr_party or {})
    enriched = _merge_empty_party_fields(sender_fields, ocr, role="sender")
    out_meta = dict(match_meta)
    if enriched != sender_fields:
        out_meta["buzzword_ocr_enriched"] = True
    if _party_fields_have_meaningful_data(enriched, role="sender"):
        return enriched, out_meta

    kind = str(entity_kind or "").strip()
    text_entity = None
    text_sender: dict[str, Any] = {}
    text_meta: dict[str, Any] = {}
    if kind == "subunternehmer":
        text_entity, text_sender, text_meta = resolve_validated_contractor_sender(
            db,
            invoice_text=invoice_text,
            ocr_party=ocr,
            filename_hint=filename_hint,
        )
    elif kind == "lieferant":
        text_entity, text_sender, text_meta = resolve_validated_supplier_sender(
            db,
            invoice_text=invoice_text,
            ocr_party=ocr,
        )

    if text_entity is not None and locked_entity_id and str(text_entity.id) != str(locked_entity_id):
        out_meta["text_match_skipped_entity_lock"] = str(text_entity.id)
        enriched = _merge_empty_party_fields(enriched, text_sender, role="sender")
        return enriched, out_meta

    enriched = _merge_empty_party_fields(enriched, text_sender, role="sender")
    if text_meta:
        out_meta = {**out_meta, **text_meta, "enriched_from": "invoice_text_buzzword"}
    return enriched, out_meta


def _field_token_in_invoice_text(invoice_text: str, value: str | None) -> bool:
    token = _normalize_name_token(value)
    blob = _normalize_name_token(invoice_text)
    if not token or not blob:
        return False
    if token in blob:
        return True
    if len(token) >= 4:
        overlap = _company_match_tokens(value) & set(re.findall(r"[a-z0-9]{3,}", blob))
        return bool(overlap)
    return False


def validate_party_fields_against_text(
    party_fields: dict[str, Any],
    invoice_text: str,
    *,
    role: str,
) -> tuple[dict[str, Any], list[str]]:
    """Flag DB party fields missing from invoice text; DB master values stay authoritative."""
    prefix = "sender_" if str(role or "").strip().lower() == "sender" else "recipient_"
    out = dict(party_fields or {})
    flags: list[str] = []
    checks = ("company", "street", "hausnr", "plz", "city")
    for label in checks:
        key = f"{prefix}{label}"
        val = str(out.get(key) or "").strip()
        if not val:
            continue
        if _field_token_in_invoice_text(invoice_text, val):
            continue
        flags.append(f"{key}_not_in_text")
    for person_key in (f"{prefix}name", f"{prefix}firstname"):
        val = str(out.get(person_key) or "").strip()
        if not val:
            continue
        if not _field_token_in_invoice_text(invoice_text, val):
            flags.append(f"{person_key}_not_in_text")
    return out, flags


def find_best_customer_by_invoice_text(
    db: Session,
    *,
    invoice_text: str,
    ocr_party: dict[str, Any] | None = None,
) -> tuple[Any | None, dict[str, Any]]:
    """Score customers against invoice document text (mirror of mandant recipient match)."""
    from app.models.customer import Customer
    from app.models.customer_contact import CustomerContact

    ocr_party = dict(ocr_party or {})
    ocr_company_raw = str(ocr_party.get("recipient_company") or "").strip()
    if looks_like_recipient_label_garbage(ocr_company_raw):
        ocr_party["recipient_company"] = None
    customers = db.execute(select(Customer).where(Customer.deleted_at.is_(None))).scalars().all()
    if not customers:
        return None, {"score": 0, "reasons": [], "validated": False}
    contacts = db.execute(select(CustomerContact).where(CustomerContact.deleted_at.is_(None))).scalars().all()
    contacts_by_customer: dict[str, list[CustomerContact]] = {}
    for contact in contacts:
        cid = str(contact.customer_id or "").strip()
        if cid:
            contacts_by_customer.setdefault(cid, []).append(contact)

    text_blob = str(invoice_text or "").strip()
    blob_norm = _normalize_name_token(text_blob)
    if not blob_norm:
        return None, {"score": 0, "reasons": [], "validated": False}

    ocr_company = str(ocr_party.get("recipient_company") or "").strip()
    recipient_company_norm = _normalize_name_token(ocr_company)

    candidates: list[tuple[Any, int, bool, list[str]]] = []
    for customer in customers:
        score = 0
        anchor = False
        reasons: list[str] = []
        company_norm = _normalize_name_token(customer.company_name)
        if company_norm and company_norm in blob_norm:
            score += 5
            anchor = True
            reasons.append("company_in_invoice_text")
        if company_norm and recipient_company_norm and company_norm == recipient_company_norm:
            score += 4
            anchor = True
            reasons.append("ocr_recipient_company_exact")
        street_norm = _normalize_name_token(customer.street)
        if street_norm and street_norm in blob_norm:
            score += 2
            anchor = True
            reasons.append("street_in_invoice_text")
        plz = str(customer.postal_code or "").strip()
        if plz and _normalize_name_token(plz) in blob_norm:
            score += 2
            anchor = True
            reasons.append("postal_code_in_invoice_text")
        city_norm = _normalize_name_token(customer.city)
        if city_norm and city_norm in blob_norm:
            score += 1
            reasons.append("city_in_invoice_text")

        for contact in contacts_by_customer.get(str(customer.id), []):
            last_norm = _normalize_name_token(contact.last_name)
            first_norm = _normalize_name_token(contact.first_name)
            full_norm = f"{first_norm}{last_norm}" if first_norm and last_norm else last_norm
            if full_norm and full_norm in blob_norm:
                score += 2
                anchor = True
                reasons.append("contact_name_in_invoice_text")
                break

        if not anchor or score < 4:
            continue
        candidates.append((customer, score, anchor, reasons))

    if not candidates:
        return None, {"score": 0, "reasons": ["no_customer_text_match"], "validated": False}

    candidates.sort(key=lambda row: (-row[1], -len(row[3]), str(row[0].company_name or "")))
    best_customer, best_score, _, best_reasons = candidates[0]
    meta: dict[str, Any] = {
        "score": best_score,
        "reasons": best_reasons,
        "validated": True,
        "source": "invoice_text_db_match",
    }
    if len(candidates) > 1 and candidates[1][1] == best_score:
        meta["ambiguous"] = True
        meta["runner_up"] = str(candidates[1][0].company_name or "")
    return best_customer, meta


def _load_customer_from_identity_candidate(db: Session, candidate: dict[str, Any]) -> Any | None:
    from uuid import UUID

    from app.models.customer import Customer
    from app.models.customer_contact import CustomerContact

    kind = str(candidate.get("kind") or "").strip()
    entity_id = str(candidate.get("entity_id") or "").strip()
    if not entity_id:
        return None
    try:
        entity_uuid = UUID(entity_id)
    except (ValueError, TypeError):
        return None
    if kind == "kunde":
        customer = db.get(Customer, entity_uuid)
        if customer is not None and customer.deleted_at is None:
            return customer
        return None
    if kind == "kundenkontakt":
        contact = db.get(CustomerContact, entity_uuid)
        if contact is None or contact.deleted_at is None or not contact.customer_id:
            return None
        customer = db.get(Customer, contact.customer_id)
        if customer is not None and customer.deleted_at is None:
            return customer
    return None


def resolve_mandant_sender_by_email(
    db: Session,
    *,
    mailbox: str | None,
    sender_email: str | None,
    invoice_text: str | None = None,
) -> tuple[Any | None, dict[str, Any], dict[str, Any]]:
    """Resolve mandant as invoice sender for outgoing invoices (email-first, text fallback)."""
    from uuid import UUID

    from app.models.mandant import Mandant
    from app.models.mandant_contact import MandantContact
    from app.services.matchers.email_bool import extract_email_domain, is_internal_mailbox_email, resolve_identity_candidates

    emails: list[str] = []
    for raw in (sender_email, mailbox):
        low = str(raw or "").strip().lower()
        if low and low not in emails:
            emails.append(low)

    for email in emails:
        if not is_internal_mailbox_email(email, mailbox):
            continue
        contact = db.execute(
            select(MandantContact).where(
                MandantContact.deleted_at.is_(None),
                MandantContact.active.is_(True),
                MandantContact.email.is_not(None),
                MandantContact.email.ilike(email),
            )
        ).scalar_one_or_none()
        if contact is not None and contact.mandant_id:
            mandant = db.get(Mandant, contact.mandant_id)
            if mandant is not None and mandant.deleted_at is None:
                return mandant, mandant_sender_db_fields(mandant), {
                    "source": "mandant_contact_email",
                    "email": email,
                    "validated": True,
                }

    for email in emails:
        domain = extract_email_domain(email)
        if not domain:
            continue
        mandants = db.execute(
            select(Mandant).where(
                Mandant.deleted_at.is_(None),
                Mandant.email_domain.is_not(None),
                Mandant.email_domain.ilike(domain),
            )
        ).scalars().all()
        if len(mandants) == 1:
            mandant = mandants[0]
            return mandant, mandant_sender_db_fields(mandant), {
                "source": "mandant_email_domain",
                "domain": domain,
                "validated": True,
            }

    lookup_email = next((e for e in emails if is_internal_mailbox_email(e, mailbox)), None)
    if lookup_email:
        candidates = resolve_identity_candidates(
            db,
            sender_email=lookup_email,
            sender_name=None,
            subject=None,
            body_preview=None,
            signature_text=None,
            attachment_names=[],
            mailbox=mailbox,
            direction="sent",
        )
        mandant_candidates = [c for c in candidates if str(c.get("kind") or "") in {"mandant", "mandantkontakt"}]
        if mandant_candidates:
            best = mandant_candidates[0]
            mandant = None
            if str(best.get("kind") or "") == "mandant":
                try:
                    mandant = db.get(Mandant, UUID(str(best.get("entity_id"))))
                except (ValueError, TypeError):
                    mandant = None
            elif str(best.get("kind") or "") == "mandantkontakt":
                contact = db.get(MandantContact, UUID(str(best.get("entity_id"))))
                if contact is not None and contact.mandant_id:
                    mandant = db.get(Mandant, contact.mandant_id)
            if mandant is not None and mandant.deleted_at is None:
                return mandant, mandant_sender_db_fields(mandant), {
                    "source": str(best.get("source") or "identity_mandant"),
                    "reason": str(best.get("reason") or ""),
                    "validated": True,
                }

    if invoice_text:
        mandant, meta = find_best_mandant_by_invoice_text(db, invoice_text=invoice_text)
        if mandant is not None:
            return mandant, mandant_sender_db_fields(mandant), meta
    return None, {}, {"source": "none", "validated": False}


def resolve_mandant_recipient_by_email(
    db: Session,
    *,
    mailbox: str | None,
    recipient_emails: list[str] | None,
    invoice_text: str | None = None,
) -> tuple[Any | None, dict[str, Any], dict[str, Any]]:
    """Resolve mandant as invoice recipient for incoming invoices (email-first, text fallback)."""
    from uuid import UUID

    from app.models.mandant import Mandant
    from app.models.mandant_contact import MandantContact
    from app.services.matchers.email_bool import extract_email_domain, is_internal_mailbox_email, resolve_identity_candidates

    emails: list[str] = []
    for raw in recipient_emails or []:
        low = str(raw or "").strip().lower()
        if low and low not in emails:
            emails.append(low)

    for email in emails:
        if not is_internal_mailbox_email(email, mailbox):
            continue
        contact = db.execute(
            select(MandantContact).where(
                MandantContact.deleted_at.is_(None),
                MandantContact.active.is_(True),
                MandantContact.email.is_not(None),
                MandantContact.email.ilike(email),
            )
        ).scalar_one_or_none()
        if contact is not None and contact.mandant_id:
            mandant = db.get(Mandant, contact.mandant_id)
            if mandant is not None and mandant.deleted_at is None:
                return mandant, mandant_recipient_db_fields(mandant), {
                    "source": "mandant_contact_recipient_email",
                    "email": email,
                    "validated": True,
                    "reasons": ["mandant_contact_recipient_email"],
                }

    for email in emails:
        if not is_internal_mailbox_email(email, mailbox):
            continue
        domain = extract_email_domain(email)
        if not domain:
            continue
        mandants = db.execute(
            select(Mandant).where(
                Mandant.deleted_at.is_(None),
                Mandant.email_domain.is_not(None),
                Mandant.email_domain.ilike(domain),
            )
        ).scalars().all()
        if len(mandants) == 1:
            mandant = mandants[0]
            return mandant, mandant_recipient_db_fields(mandant), {
                "source": "mandant_recipient_email_domain",
                "domain": domain,
                "validated": True,
                "reasons": ["mandant_recipient_email_domain"],
            }

    for email in emails:
        if not is_internal_mailbox_email(email, mailbox):
            continue
        candidates = resolve_identity_candidates(
            db,
            sender_email=email,
            sender_name=None,
            subject=None,
            body_preview=None,
            signature_text=None,
            attachment_names=[],
            mailbox=mailbox,
            direction="received",
        )
        mandant_candidates = [c for c in candidates if str(c.get("kind") or "") in {"mandant", "mandantkontakt"}]
        if mandant_candidates:
            best = mandant_candidates[0]
            mandant = None
            if str(best.get("kind") or "") == "mandant":
                try:
                    mandant = db.get(Mandant, UUID(str(best.get("entity_id"))))
                except (ValueError, TypeError):
                    mandant = None
            elif str(best.get("kind") or "") == "mandantkontakt":
                contact = db.get(MandantContact, UUID(str(best.get("entity_id"))))
                if contact is not None and contact.mandant_id:
                    mandant = db.get(Mandant, contact.mandant_id)
            if mandant is not None and mandant.deleted_at is None:
                return mandant, mandant_recipient_db_fields(mandant), {
                    "source": str(best.get("source") or "identity_mandant_recipient_email"),
                    "reason": str(best.get("reason") or ""),
                    "validated": True,
                    "reasons": ["identity_mandant_recipient_email"],
                }

    if invoice_text:
        mandant, meta = find_best_mandant_by_invoice_text(db, invoice_text=invoice_text)
        if mandant is not None:
            return mandant, mandant_recipient_db_fields(mandant), meta
    return None, {}, {"source": "none", "validated": False}


def resolve_validated_customer_recipient(
    db: Session,
    *,
    invoice_text: str,
    counterparty_emails: list[str] | None = None,
    mailbox: str | None = None,
    ocr_party: dict[str, Any] | None = None,
) -> tuple[Any | None, dict[str, Any], dict[str, Any]]:
    """Resolve customer as invoice recipient for outgoing invoices (email-first, text fallback)."""
    from app.services.matchers.email_bool import resolve_identity_candidates

    counterparty = [str(e or "").strip().lower() for e in (counterparty_emails or []) if str(e or "").strip()]
    lookup_email = counterparty[0] if counterparty else None
    if lookup_email:
        candidates = resolve_identity_candidates(
            db,
            sender_email=lookup_email,
            sender_name=None,
            subject=None,
            body_preview=None,
            signature_text=None,
            attachment_names=[],
            recipient_hints=counterparty,
            mailbox=mailbox,
            direction="sent",
        )
        customer_candidates = [c for c in candidates if str(c.get("kind") or "") in {"kunde", "kundenkontakt"}]
        exact = [c for c in customer_candidates if str(c.get("source") or "") == "exact_email"]
        pick_pool = exact or customer_candidates
        if pick_pool:
            best = pick_pool[0]
            customer = _load_customer_from_identity_candidate(db, best)
            if customer is not None:
                return customer, customer_recipient_db_fields(customer), {
                    "source": str(best.get("source") or "identity_customer"),
                    "reason": str(best.get("reason") or ""),
                    "validated": True,
                    "score": float(best.get("score") or 0.0),
                }

    customer, meta = find_best_customer_by_invoice_text(db, invoice_text=invoice_text, ocr_party=ocr_party)
    if customer is None:
        return None, {}, meta
    return customer, customer_recipient_db_fields(customer), meta


_BAEUMEL_NAME_TOKENS = frozenset(
    {
        _normalize_name_token("Bäumel"),
        _normalize_name_token("Baumel"),
        _normalize_name_token("Baeumel"),
    }
)
_ASKB_NAME_TOKEN = _normalize_name_token("ASKB")
_THOMAS_NAME_TOKEN = _normalize_name_token("Thomas")


def is_thomas_baeumel_mail_sender(sender_email: str | None) -> bool:
    """Gate for proxy-forwarded invoice edge case (Thomas forwards third-party invoices)."""
    email = str(sender_email or "").strip().lower()
    if not email or "@" not in email:
        return False
    local = email.split("@", 1)[0]
    local_norm = _normalize_name_token(local)
    if not local_norm:
        return False
    has_thomas = _THOMAS_NAME_TOKEN in local_norm or local_norm.startswith("thomas")
    has_baumel = any(token and token in local_norm for token in _BAEUMEL_NAME_TOKENS)
    return has_thomas and has_baumel


def invoice_mentions_thomas_baeumel_or_askb_party(
    invoice_text: str,
    ocr_party: dict[str, Any] | None = None,
) -> bool:
    """True when Thomas/Bäumel or ASKB appear as invoice parties (not proxy-forward case)."""
    ocr = dict(ocr_party or {})
    seller_blob = " ".join(
        str(ocr.get(key) or "")
        for key in ("sender_company", "sender_name", "sender_firstname")
    )
    seller_norm = _normalize_name_token(seller_blob)
    text_norm = _normalize_name_token(invoice_text)
    for baumel_token in _BAEUMEL_NAME_TOKENS:
        if not baumel_token:
            continue
        if baumel_token in seller_norm:
            return True
        if baumel_token in text_norm and (
            _THOMAS_NAME_TOKEN in seller_norm
            or _THOMAS_NAME_TOKEN in text_norm
        ):
            return True
    if _ASKB_NAME_TOKEN and (_ASKB_NAME_TOKEN in seller_norm or _ASKB_NAME_TOKEN in text_norm):
        return True
    return False


def supplier_sender_db_fields(supplier: Any) -> dict[str, Any]:
    return {
        "sender_name": supplier.name,
        "sender_firstname": supplier.first_name,
        "sender_company": supplier.company or supplier.name,
        "sender_street": supplier.street,
        "sender_hausnr": supplier.house_number,
        "sender_plz": supplier.postal_code,
        "sender_city": supplier.city,
        "sender_country": supplier.country or "Polen",
        "sender_email": supplier.email,
    }


def find_best_supplier_by_invoice_text(
    db: Session,
    *,
    invoice_text: str,
    ocr_party: dict[str, Any] | None = None,
) -> tuple[Any | None, dict[str, Any]]:
    """Score suppliers against invoice seller OCR + document text."""
    from app.models.supplier import Supplier

    ocr_party = dict(ocr_party or {})
    seller_blob = " ".join(
        filter(
            None,
            [
                str(ocr_party.get("sender_company") or ""),
                str(ocr_party.get("sender_name") or ""),
                str(ocr_party.get("sender_firstname") or ""),
            ],
        )
    )
    blob_norm = _normalize_name_token(invoice_text)
    seller_norm = _normalize_name_token(seller_blob)
    if not seller_norm and not blob_norm:
        return None, {"score": 0, "reasons": [], "validated": False}

    suppliers = db.execute(select(Supplier).where(Supplier.deleted_at.is_(None))).scalars().all()
    candidates: list[tuple[Any, int, list[str]]] = []
    for supplier in suppliers:
        score = 0
        reasons: list[str] = []
        name = str(supplier.name or "").strip()
        company = str(supplier.company or "").strip()
        first = str(supplier.first_name or "").strip()
        email = str(supplier.email or "").strip().lower()

        company_norm = _normalize_name_token(company)
        name_norm = _normalize_name_token(name)
        first_norm = _normalize_name_token(first)
        if company_norm and company_norm in seller_norm:
            score += 6
            reasons.append("sender_company_in_party")
        if company_norm and company_norm in blob_norm:
            score += 5
            reasons.append("supplier_company_in_invoice_text")
        if name_norm and name_norm in blob_norm:
            score += 4
            reasons.append("supplier_name_in_invoice_text")
        if first_norm and first_norm in blob_norm:
            score += 2
            reasons.append("supplier_first_name_in_text")
        if email and email in str(invoice_text or "").lower():
            score += 8
            reasons.append("supplier_email_in_invoice_text")
        overlap = _company_match_tokens(company or name) & _company_match_tokens(
            seller_blob or str(invoice_text or "")[:800]
        )
        strong_overlap = {token for token in overlap if len(token) >= 4 and token not in {"services"}}
        if len(strong_overlap) >= 2:
            score += 4
            reasons.append("company_token_overlap")
        elif len(strong_overlap) == 1:
            score += 2
            reasons.append("company_token_overlap_single")

        anchor = bool(
            (company_norm and (company_norm in seller_norm or company_norm in blob_norm))
            or (name_norm and name_norm in blob_norm)
            or (email and email in str(invoice_text or "").lower())
        )
        if not anchor or score < 4:
            continue
        candidates.append((supplier, score, reasons))

    if not candidates:
        return None, {"score": 0, "reasons": ["no_supplier_text_match"], "validated": False}

    candidates.sort(key=lambda row: (-row[1], -len(row[2]), str(row[0].company or row[0].name or "")))
    best_supplier, best_score, best_reasons = candidates[0]
    meta: dict[str, Any] = {
        "score": best_score,
        "reasons": best_reasons,
        "validated": True,
        "source": "invoice_text_db_match",
    }
    if len(candidates) > 1 and candidates[1][1] == best_score:
        meta["ambiguous"] = True
        meta["runner_up"] = str(candidates[1][0].company or candidates[1][0].name or "")
    return best_supplier, meta


def resolve_validated_supplier_sender(
    db: Session,
    *,
    invoice_text: str,
    ocr_party: dict[str, Any] | None = None,
) -> tuple[Any | None, dict[str, Any], dict[str, Any]]:
    supplier, meta = find_best_supplier_by_invoice_text(
        db,
        invoice_text=invoice_text,
        ocr_party=ocr_party,
    )
    if supplier is None:
        return None, {}, meta
    sender_db = supplier_sender_db_fields(supplier)
    sender_db, flags = validate_party_fields_against_text(sender_db, invoice_text, role="sender")
    meta = dict(meta)
    meta["validation_flags"] = flags
    return supplier, sender_db, meta


def resolve_thomas_baeumel_proxy_invoice_parties(
    db: Session,
    *,
    invoice_text: str,
    ocr_party: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Document-based sender/recipient when Thomas Bäumel forwards a third-party invoice."""
    mandant, recipient_db, mandant_meta = resolve_validated_mandant_recipient(
        db,
        invoice_text=invoice_text,
        ocr_party=ocr_party,
    )
    recipient_db, recipient_flags = validate_party_fields_against_text(
        recipient_db, invoice_text, role="recipient"
    )
    supplier, sender_fields, supplier_meta = resolve_validated_supplier_sender(
        db,
        invoice_text=invoice_text,
        ocr_party=ocr_party,
    )
    sender_flags: list[str] = list(supplier_meta.get("validation_flags") or [])
    return {
        "invoice_type": "incoming",
        "mandant": mandant,
        "matched_mandant": mandant,
        "supplier": supplier,
        "sender_fields": sender_fields,
        "recipient_fields": recipient_db,
        "mandant_id": str(mandant.id) if mandant is not None else None,
        "supplier_id": str(supplier.id) if supplier is not None else None,
        "mandant_match_meta": mandant_meta,
        "supplier_match_meta": supplier_meta,
        "contractor_match_meta": {"score": 0, "reasons": ["proxy_mail_sender_edge_case"], "validated": False},
        "validation_flags": recipient_flags + sender_flags,
        "proxy_mail_sender_edge_case": True,
    }


def _db_sender_matches_document(
    sender_db: dict[str, Any] | None,
    invoice_text: str | None,
    ocr_party: dict[str, Any] | None,
) -> bool:
    """True when the DB-locked sender (mail-matched entity) is actually the document seller.

    Generic accountant/proxy guard: when an accountant/bookkeeper (e.g. matched via their email)
    forwards or issues an invoice for a third party, the mail-matched entity is NOT the document
    seller. In that case the DB master must not overwrite the document seller. Returns True
    (keep DB master) when the entity's company/name is found among the document seller OCR fields
    or invoice text; returns False only when there is a clear mismatch.
    """
    db = dict(sender_db or {})
    label = str(db.get("sender_company") or db.get("sender_name") or "").strip()
    label_norm = _normalize_name_token(label)
    if not label_norm:
        return True  # nothing to compare -> do not trigger proxy handling
    ocr = dict(ocr_party or {})
    seller_blob = " ".join(
        str(ocr.get(key) or "") for key in ("sender_company", "sender_name", "sender_firstname")
    )
    seller_norm = _normalize_name_token(seller_blob)
    text_norm = _normalize_name_token(invoice_text or "")
    if label_norm and (label_norm in seller_norm or label_norm in text_norm):
        return True
    db_tokens = _company_match_tokens(label)
    doc_tokens = _company_match_tokens(seller_blob or str(invoice_text or "")[:1200])
    overlap = {token for token in (db_tokens & doc_tokens) if len(token) >= 4}
    return len(overlap) >= 1


def _ocr_has_seller_party(ocr_party: dict[str, Any] | None) -> bool:
    ocr = dict(ocr_party or {})
    return bool(
        str(ocr.get("sender_company") or "").strip()
        or str(ocr.get("sender_name") or "").strip()
    )


def resolve_invoice_parties(
    db: Session,
    *,
    item: Any,
    invoice_text: str,
    invoice_type: str,
    ocr_party: dict[str, Any] | None = None,
    matching_context: dict[str, Any] | None = None,
    filename_hint: str | None = None,
) -> dict[str, Any]:
    """Orchestrate party resolution for incoming vs outgoing invoice preview/commit."""
    ctx = dict(matching_context or {})
    ocr = dict(ocr_party or {})
    direction = str(ctx.get("direction") or "").strip().lower()
    resolved_type = str(invoice_type or "").strip().lower()
    if resolved_type != "outgoing" and direction == "sent":
        resolved_type = "outgoing"

    if resolved_type == "outgoing":
        mandant, sender_db, mandant_meta = resolve_mandant_sender_by_email(
            db,
            mailbox=getattr(item, "mailbox", None),
            sender_email=getattr(item, "sender_email", None),
            invoice_text=invoice_text,
        )
        sender_db = _merge_empty_party_fields(sender_db, ocr, role="sender")
        sender_db, sender_flags = validate_party_fields_against_text(sender_db, invoice_text, role="sender")
        customer, recipient_db, customer_meta = resolve_validated_customer_recipient(
            db,
            invoice_text=invoice_text,
            counterparty_emails=list(ctx.get("counterparty_emails") or []),
            mailbox=getattr(item, "mailbox", None),
            ocr_party=ocr,
        )
        if customer is not None and not _party_fields_have_meaningful_data(recipient_db, role="recipient"):
            recipient_db = _merge_empty_party_fields(recipient_db, ocr, role="recipient")
            if not _party_fields_have_meaningful_data(recipient_db, role="recipient"):
                text_customer, text_meta = find_best_customer_by_invoice_text(
                    db,
                    invoice_text=invoice_text,
                    ocr_party=ocr,
                )
                if text_customer is not None and str(text_customer.id) == str(customer.id):
                    recipient_db = _merge_empty_party_fields(
                        recipient_db,
                        customer_recipient_db_fields(text_customer),
                        role="recipient",
                    )
                    customer_meta = {**customer_meta, **text_meta, "enriched_from": "invoice_text_buzzword"}
                elif text_customer is not None:
                    customer_meta = {**customer_meta, "text_match_skipped_customer_lock": str(text_customer.id)}
        recipient_db, recipient_flags = validate_party_fields_against_text(recipient_db, invoice_text, role="recipient")
        return {
            "invoice_type": "outgoing",
            "mandant": mandant,
            "customer": customer,
            "matched_mandant": mandant,
            "sender_fields": sender_db,
            "recipient_fields": recipient_db,
            "mandant_id": str(mandant.id) if mandant is not None else None,
            "customer_id": str(customer.id) if customer is not None else None,
            "mandant_match_meta": mandant_meta,
            "customer_match_meta": customer_meta,
            "validation_flags": sender_flags + recipient_flags,
        }

    mail_sender = str(getattr(item, "sender_email", "") or "").strip()
    if is_thomas_baeumel_mail_sender(mail_sender) and not invoice_mentions_thomas_baeumel_or_askb_party(
        invoice_text,
        ocr,
    ):
        return resolve_thomas_baeumel_proxy_invoice_parties(
            db,
            invoice_text=invoice_text,
            ocr_party=ocr,
        )

    mandant, recipient_db, meta = resolve_mandant_recipient_by_email(
        db,
        mailbox=getattr(item, "mailbox", None),
        recipient_emails=list(ctx.get("recipient_addresses") or []),
        invoice_text=None,
    )
    if mandant is None:
        mandant, recipient_db, meta = resolve_validated_mandant_recipient(
            db,
            invoice_text=invoice_text,
            ocr_party=ocr,
        )
    elif not _party_fields_have_meaningful_data(recipient_db, role="recipient"):
        mandant, recipient_db, meta = _enrich_recipient_after_db_match(
            db,
            mandant=mandant,
            recipient_db=recipient_db,
            meta=meta,
            invoice_text=invoice_text,
            ocr_party=ocr,
        )
    recipient_db = _merge_empty_party_fields(recipient_db, ocr, role="recipient")
    recipient_db, recipient_flags = validate_party_fields_against_text(recipient_db, invoice_text, role="recipient")
    sender_fields: dict[str, Any] = {}
    contractor_match_meta: dict[str, Any] = {"score": 0, "reasons": [], "validated": False}
    entity_kind = str(getattr(item, "entity_kind", "") or "").strip()
    identity_source = str(ctx.get("identity_source") or "").strip().lower()
    locked_sender_id: str | None = None
    if entity_kind == "subunternehmer":
        contractor_id = resolve_subcontractor_contractor_id(
            db,
            entity_kind=entity_kind,
            entity_id=getattr(item, "prematch_entity_id", None),
        )
        if contractor_id is not None:
            from app.models.contractor import Contractor

            contractor = db.get(Contractor, contractor_id)
            if contractor is not None and contractor.deleted_at is None:
                locked_sender_id = str(contractor.id)
                sender_fields = contractor_sender_db_fields(contractor)
                contractor_match_meta = {
                    "score": 99,
                    "reasons": ["prematch_contractor_db"],
                    "validated": True,
                }
        if not _party_fields_have_meaningful_data(sender_fields, role="sender"):
            sender_fields, contractor_match_meta = _enrich_sender_after_db_match(
                db,
                entity_kind=entity_kind,
                locked_entity_id=locked_sender_id,
                sender_fields=sender_fields,
                match_meta=contractor_match_meta,
                invoice_text=invoice_text,
                ocr_party=ocr,
                filename_hint=filename_hint,
            )
        elif identity_source == "exact_email" and _party_fields_have_meaningful_data(sender_fields, role="sender"):
            contractor_match_meta = {
                **contractor_match_meta,
                "reasons": list(dict(contractor_match_meta).get("reasons") or []) + ["exact_email_db_sender_lock"],
            }
        sender_fields = _merge_empty_party_fields(sender_fields, ocr, role="sender")
        if sender_fields:
            sender_fields, sender_flags = validate_party_fields_against_text(
                sender_fields, invoice_text, role="sender"
            )
            recipient_flags.extend(sender_flags)
    elif entity_kind == "lieferant":
        from uuid import UUID

        from app.models.supplier import Supplier

        supplier_id_raw = str(getattr(item, "prematch_entity_id", "") or "").strip()
        supplier = None
        try:
            supplier_uuid = UUID(supplier_id_raw) if supplier_id_raw else None
        except (ValueError, TypeError):
            supplier_uuid = None
        if supplier_uuid is not None:
            supplier = db.get(Supplier, supplier_uuid)
            if supplier is not None and supplier.deleted_at is None:
                locked_sender_id = str(supplier.id)
                sender_fields = supplier_sender_db_fields(supplier)
                contractor_match_meta = {
                    "score": 99,
                    "reasons": ["prematch_supplier_db"],
                    "validated": True,
                }
        if not _party_fields_have_meaningful_data(sender_fields, role="sender"):
            sender_fields, contractor_match_meta = _enrich_sender_after_db_match(
                db,
                entity_kind=entity_kind,
                locked_entity_id=locked_sender_id,
                sender_fields=sender_fields,
                match_meta=contractor_match_meta,
                invoice_text=invoice_text,
                ocr_party=ocr,
                filename_hint=filename_hint,
            )
        elif (
            identity_source == "exact_email"
            and _party_fields_have_meaningful_data(sender_fields, role="sender")
            and not _db_sender_matches_document(sender_fields, invoice_text, ocr)
            and _ocr_has_seller_party(ocr)
        ):
            # Generic accountant/proxy: the email-matched supplier is NOT the document seller
            # (e.g. a bookkeeper forwarding a third-party invoice). Prefer the document seller
            # instead of locking the mail entity's DB master onto the invoice.
            doc_supplier, doc_sender, doc_meta = resolve_validated_supplier_sender(
                db, invoice_text=invoice_text, ocr_party=ocr
            )
            if _party_fields_have_meaningful_data(doc_sender, role="sender"):
                sender_fields = doc_sender
                locked_sender_id = str(doc_supplier.id) if doc_supplier is not None else None
                contractor_match_meta = {
                    **doc_meta,
                    "reasons": list(dict(doc_meta).get("reasons") or []) + ["proxy_mail_sender_document_seller"],
                    "validated": True,
                }
            else:
                sender_fields = _merge_empty_party_fields({}, ocr, role="sender")
                contractor_match_meta = {
                    "score": 10,
                    "reasons": ["proxy_mail_sender_ocr_seller"],
                    "validated": False,
                }
        elif identity_source == "exact_email" and _party_fields_have_meaningful_data(sender_fields, role="sender"):
            contractor_match_meta = {
                **contractor_match_meta,
                "reasons": list(dict(contractor_match_meta).get("reasons") or []) + ["exact_email_db_sender_lock"],
            }
        sender_fields = _merge_empty_party_fields(sender_fields, ocr, role="sender")
        if sender_fields:
            sender_fields, sender_flags = validate_party_fields_against_text(
                sender_fields, invoice_text, role="sender"
            )
            recipient_flags.extend(sender_flags)
    elif entity_kind in {"mandantkontakt", "mandant"}:
        # Mandant contact / mandant (e.g. an accountant who is also a mandant bookkeeper) on the
        # incoming path. There is no contractor/supplier DB lock here, so the sender address would
        # otherwise stay empty. Resolve the document seller (DB supplier match first, else OCR) so
        # the prefill carries the actual invoice sender address.
        doc_supplier, doc_sender, doc_meta = resolve_validated_supplier_sender(
            db, invoice_text=invoice_text, ocr_party=ocr
        )
        if _party_fields_have_meaningful_data(doc_sender, role="sender"):
            sender_fields = doc_sender
            locked_sender_id = str(doc_supplier.id) if doc_supplier is not None else None
            contractor_match_meta = {
                **doc_meta,
                "reasons": list(dict(doc_meta).get("reasons") or []) + ["mandantkontakt_document_seller"],
                "validated": True,
            }
        elif _ocr_has_seller_party(ocr):
            sender_fields = _merge_empty_party_fields({}, ocr, role="sender")
            contractor_match_meta = {
                "score": 10,
                "reasons": ["mandantkontakt_ocr_sender_backfill"],
                "validated": False,
            }
        if sender_fields:
            sender_fields, sender_flags = validate_party_fields_against_text(
                sender_fields, invoice_text, role="sender"
            )
            recipient_flags.extend(sender_flags)
    return {
        "invoice_type": "incoming",
        "mandant": mandant,
        "matched_mandant": mandant,
        "sender_fields": sender_fields,
        "recipient_fields": recipient_db,
        "mandant_id": str(mandant.id) if mandant is not None else None,
        "mandant_match_meta": meta,
        "contractor_match_meta": contractor_match_meta,
        "validation_flags": recipient_flags,
    }


def resolve_subcontractor_contractor_id(
    db: Session,
    *,
    entity_kind: str | None,
    entity_id: str | None,
) -> "UUID | None":
    """Resolve prematch to contractor UUID (never contact UUID) for invoice sender reference."""
    from uuid import UUID

    from app.models.contractor import Contractor
    from app.models.contractor_contact import ContractorContact

    kind = str(entity_kind or "").strip()
    ref = str(entity_id or "").strip()
    if not ref:
        return None
    try:
        entity_uuid = UUID(ref)
    except (ValueError, TypeError):
        return None
    if kind == "subunternehmer":
        contractor = db.get(Contractor, entity_uuid)
        if contractor and contractor.deleted_at is None:
            return contractor.id
        return None
    if kind == "subunternehmerkontakt":
        contact = db.get(ContractorContact, entity_uuid)
        if contact and contact.deleted_at is None and contact.contractor_id:
            return contact.contractor_id
        return None
    # Fallback: ref might be contact UUID while kind already remapped.
    contact = db.get(ContractorContact, entity_uuid)
    if contact and contact.deleted_at is None and contact.contractor_id:
        return contact.contractor_id
    contractor = db.get(Contractor, entity_uuid)
    if contractor and contractor.deleted_at is None:
        return contractor.id
    return None


def resolve_mandant_recipient_contact_prefill(
    db: Session,
    *,
    mandant_id: Any | None,
    recipient_company: str | None = None,
    invoice_text: str | None = None,
) -> dict[str, str | None]:
    """Return recipient person fields only when contact name appears in invoice text."""
    from uuid import UUID

    from app.models.mandant import Mandant
    from app.models.mandant_contact import MandantContact

    try:
        mandant: Mandant | None = None
        if mandant_id is not None:
            try:
                mandant = db.get(Mandant, UUID(str(mandant_id)))
            except (ValueError, TypeError):
                mandant = None
            if mandant is not None and mandant.deleted_at is not None:
                mandant = None
        if mandant is None:
            return {}
        contacts = db.execute(
            select(MandantContact)
            .where(
                MandantContact.mandant_id == mandant.id,
                MandantContact.deleted_at.is_(None),
                MandantContact.active.is_(True),
            )
            .order_by(MandantContact.last_name.asc(), MandantContact.first_name.asc())
        ).scalars().all()
        contact = _pick_mandant_contact(list(contacts))
        if contact is None:
            return {}
        last_name = str(contact.last_name or "").strip()
        first_name = str(contact.first_name or "").strip() or None
        if not last_name or not _looks_person_name_line(last_name):
            return {}
        text_blob = _normalize_name_token(invoice_text or "")
        if text_blob:
            last_norm = _normalize_name_token(last_name)
            first_norm = _normalize_name_token(first_name or "")
            full_norm = f"{first_norm}{last_norm}" if first_norm and last_norm else last_norm
            if last_norm and last_norm not in text_blob and (not full_norm or full_norm not in text_blob):
                return {}
        company_norm = _normalize_name_token(recipient_company or mandant.company_name)
        if company_norm and _normalize_name_token(last_name) == company_norm:
            return {}
        return {
            "recipient_name": last_name,
            "recipient_firstname": first_name,
            "mandant_contact_id": str(contact.id),
        }
    except Exception:
        return {}


def _split_person_name_simple(full_name: str | None) -> tuple[str | None, str | None]:
    text = str(full_name or "").strip()
    if not text:
        return None, None
    parts = text.split()
    if len(parts) == 1:
        return parts[0], None
    return parts[-1], " ".join(parts[:-1])


def _entity_kind_prefill_from_uuid(db: Session, kind: str, entity_uuid: "UUID") -> dict[str, Any]:
    from app.models.contractor import Contractor
    from app.models.customer import Customer
    from app.models.customer_contact import CustomerContact
    from app.models.supplier import Supplier
    from app.models.supplier_contact import SupplierContact

    if kind == "lieferant":
        supplier = db.get(Supplier, entity_uuid)
        if supplier and supplier.deleted_at is None:
            last, first = _split_person_name_simple(supplier.name)
            return {
                "sender_name": last or supplier.name,
                "sender_firstname": first or supplier.first_name,
                "sender_company": supplier.company or supplier.name,
                "sender_street": supplier.street,
                "sender_hausnr": supplier.house_number,
                "sender_plz": supplier.postal_code,
                "sender_city": supplier.city,
                "sender_country": supplier.country,
                "sender_email": supplier.email,
            }
    elif kind == "subunternehmer":
        contractor = db.get(Contractor, entity_uuid)
        if contractor and contractor.deleted_at is None:
            return {
                "sender_name": contractor.contractor_name,
                "sender_firstname": contractor.contractor_first_name,
                "sender_company": contractor.contractor_name,
                "sender_street": contractor.contractor_street,
                "sender_hausnr": contractor.contractor_house_number,
                "sender_plz": contractor.contractor_postal_code,
                "sender_city": contractor.contractor_city,
                "sender_country": contractor.contractor_country,
                "sender_email": contractor.contractor_email,
            }
    elif kind == "subunternehmerkontakt":
        from app.models.contractor_contact import ContractorContact

        contact = db.get(ContractorContact, entity_uuid)
        if contact and contact.deleted_at is None and contact.contractor_id:
            # Kontakt nur für Matching — Rechnungsdaten immer vom Subunternehmer-Stamm.
            return _entity_kind_prefill_from_uuid(db, "subunternehmer", contact.contractor_id)
    elif kind == "kunde":
        customer = db.get(Customer, entity_uuid)
        if customer and customer.deleted_at is None:
            return {
                "sender_company": customer.company_name,
                "sender_street": customer.street,
                "sender_hausnr": customer.house_number,
                "sender_plz": customer.postal_code,
                "sender_city": customer.city,
                "sender_country": customer.country,
                "sender_email": customer.customer_email,
            }
    elif kind == "kundenkontakt":
        contact = db.get(CustomerContact, entity_uuid)
        if contact and contact.deleted_at is None:
            prefill = {
                "sender_name": contact.last_name,
                "sender_firstname": contact.first_name,
                "sender_email": contact.email,
            }
            if contact.customer_id:
                parent = db.get(Customer, contact.customer_id)
                if parent and parent.deleted_at is None:
                    prefill.update(
                        {
                            "sender_company": parent.company_name,
                            "sender_street": parent.street,
                            "sender_hausnr": parent.house_number,
                            "sender_plz": parent.postal_code,
                            "sender_city": parent.city,
                            "sender_country": parent.country,
                        }
                    )
                    if not str(prefill.get("sender_email") or "").strip():
                        prefill["sender_email"] = parent.customer_email
            return prefill
    elif kind == "lieferantenkontakt":
        contact = db.get(SupplierContact, entity_uuid)
        if contact and contact.deleted_at is None:
            prefill = {
                "sender_name": contact.last_name,
                "sender_firstname": contact.first_name,
                "sender_email": contact.email,
            }
            if contact.supplier_id:
                parent = db.get(Supplier, contact.supplier_id)
                if parent and parent.deleted_at is None:
                    last, first = _split_person_name_simple(parent.name)
                    prefill.update(
                        {
                            "sender_name": contact.last_name or last or parent.name,
                            "sender_firstname": contact.first_name or first or parent.first_name,
                            "sender_company": parent.company or parent.name,
                            "sender_street": parent.street,
                            "sender_hausnr": parent.house_number,
                            "sender_plz": parent.postal_code,
                            "sender_city": parent.city,
                            "sender_country": parent.country,
                        }
                    )
                    if not str(prefill.get("sender_email") or "").strip():
                        prefill["sender_email"] = parent.email
            return prefill
    return {}


_CONTACT_KIND_BY_ENTITY = {
    "kunde": "kundenkontakt",
    "lieferant": "lieferantenkontakt",
    "subunternehmer": "subunternehmerkontakt",
    "mandant": "mandantkontakt",
}


def load_invoice_sender_master_for_stage_item(db: Session, item: Any) -> dict[str, Any]:
    """DB master prefill for invoice sender — prefer prematch contact over firm-only row."""
    reasons = dict(getattr(item, "matching_reasons", None) or {})
    contact_id = str(reasons.get("prematch_contact_id") or reasons.get("mandant_contact_id") or "").strip()
    entity_kind = str(getattr(item, "entity_kind", "") or "").strip()
    entity_id = str(getattr(item, "prematch_entity_id", "") or "").strip()
    sender_email = getattr(item, "sender_email", None)

    if contact_id:
        contact_kind = _CONTACT_KIND_BY_ENTITY.get(entity_kind) or (
            entity_kind if entity_kind.endswith("kontakt") else ""
        )
        if contact_kind:
            prefill = load_entity_master_prefill(
                db,
                entity_kind=contact_kind,
                entity_id=contact_id,
                sender_email=sender_email,
            )
            if prefill:
                return prefill

    if entity_kind.endswith("kontakt") and entity_id:
        prefill = load_entity_master_prefill(
            db,
            entity_kind=entity_kind,
            entity_id=entity_id,
            sender_email=sender_email,
        )
        if prefill:
            return prefill

    if entity_id and entity_kind:
        return load_entity_master_prefill(
            db,
            entity_kind=entity_kind,
            entity_id=entity_id,
            sender_email=sender_email,
        )
    return {}


def load_entity_master_prefill(
    db: Session,
    *,
    entity_kind: str | None,
    entity_id: str | None,
    sender_email: str | None = None,
    _seen: set[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    from uuid import UUID

    from app.services.matchers.email_bool import resolve_identity_candidates

    seen = _seen if _seen is not None else set()
    kind = str(entity_kind or "").strip()
    ref = str(entity_id or "").strip()
    prefill: dict[str, Any] = {}

    entity_uuid = None
    if ref:
        try:
            entity_uuid = UUID(ref)
        except (ValueError, TypeError):
            entity_uuid = None

    if entity_uuid is not None:
        visit_key = (kind, ref)
        if visit_key in seen:
            return {}
        seen.add(visit_key)
        prefill = _entity_kind_prefill_from_uuid(db, kind, entity_uuid)

    if prefill:
        return {k: v for k, v in prefill.items() if str(v or "").strip()}

    email = str(sender_email or "").strip().lower()
    if not email:
        return {}
    try:
        candidates = resolve_identity_candidates(
            db,
            sender_email=email,
            sender_name=None,
            subject=None,
            body_preview=None,
            signature_text=None,
            attachment_names=[],
        )
    except Exception:
        logger.exception("entity_master_prefill_identity_lookup_failed email=%s", email)
        return {}
    sender_kinds = ("subunternehmer", "subunternehmerkontakt", "lieferant", "kunde", "kundenkontakt", "lieferantenkontakt")
    ordered = sorted(
        candidates,
        key=lambda row: (
            0 if str(row.get("kind") or "") in sender_kinds else 1,
            -float(row.get("score") or 0.0),
        ),
    )
    for candidate in ordered:
        cand_kind = str(candidate.get("kind") or "").strip()
        cand_id = str(candidate.get("entity_id") or "").strip()
        if not cand_id or cand_kind not in sender_kinds:
            continue
        nested = load_entity_master_prefill(
            db,
            entity_kind=cand_kind,
            entity_id=cand_id,
            sender_email=email,
            _seen=seen,
        )
        if nested:
            return nested
    return {}


def validate_decision(decision: Decision, *, doc_type_code: str | None = None) -> tuple[Decision, list[str]]:
    from app.services.matchers.heuristic_engine import FieldEngine

    return FieldEngine.validate_decision(decision, doc_type_code=str(doc_type_code or decision.doc_type_code or ""))


__all__ = [
    "evaluate",
    "validate_decision",
    "extract_best_invoice_amount",
    "extract_invoice_amount_breakdown",
    "extract_invoice_date_with_evidence",
    "extract_invoice_number_hint",
    "extract_tax_id_with_evidence",
    "extract_total_for_currency",
    "load_entity_master_prefill",
    "load_invoice_sender_master_for_stage_item",
    "normalize_invoice_amounts",
    "normalize_invoice_number_candidate",
    "resolve_invoice_currency",
    "resolve_mandant_recipient_contact_prefill",
    "resolve_subcontractor_contractor_id",
    "resolve_validated_mandant_recipient",
    "mandant_recipient_db_fields",
    "mandant_sender_db_fields",
    "customer_recipient_db_fields",
    "find_best_mandant_by_invoice_text",
    "find_best_supplier_by_invoice_text",
    "find_best_customer_by_invoice_text",
    "validate_party_fields_against_text",
    "resolve_mandant_sender_by_email",
    "resolve_mandant_recipient_by_email",
    "resolve_validated_customer_recipient",
    "resolve_validated_supplier_sender",
    "resolve_thomas_baeumel_proxy_invoice_parties",
    "is_thomas_baeumel_mail_sender",
    "invoice_mentions_thomas_baeumel_or_askb_party",
    "resolve_invoice_parties",
]
