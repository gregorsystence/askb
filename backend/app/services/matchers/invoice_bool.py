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
    r"\bfaktura(?:\s*(?:nr\.?|numer))?\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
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


def extract_invoice_number_hint(text: str | None, *, db: Session | None = None) -> str | None:
    blob = str(text or "").strip()
    if not blob:
        return None
    for pattern in _load_invoice_nr_patterns(db):
        match = pattern.search(blob)
        if not match:
            continue
        candidate = normalize_invoice_number_candidate(match.group(1) if match.groups() else match.group(0))
        if candidate:
            return candidate
    return None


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
    kind = str(entity_kind or "").strip().lower()
    if kind in {"lieferant", "lieferantenkontakt"}:
        if _is_poland_country(sender_country) and _is_poland_country(mandant_country):
            return {
                "currency": "PLN",
                "reason": "pl_supplier_pl_mandant",
                "confidence": 0.92,
            }
    if _text_has_pln_total_without_eur(text):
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


def evaluate(ctx: InputContext) -> Decision:
    decision = Decision(doc_type_code=ctx.doc_type_code or "invoice")
    text = (ctx.text_german or ctx.text_original or "")
    has_text = bool(text.strip())
    decision.add_node(
        name="text_available",
        value=has_text,
        reason_code="text_available_ok" if has_text else "text_missing",
        confidence=1.0 if has_text else 0.0,
    )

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
        first = str(getattr(contact, "first_name", None) or "").strip().lower()
        last = str(getattr(contact, "last_name", None) or "").strip().lower()
        if first == "kai" and last == "bischoff":
            return contact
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


def resolve_mandant_recipient_contact_prefill(
    db: Session,
    *,
    mandant_id: Any | None,
    recipient_company: str | None = None,
) -> dict[str, str | None]:
    """Return recipient person fields from mandant_contacts when invoice has none."""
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
            mandant = db.execute(
                select(Mandant)
                .where(
                    Mandant.deleted_at.is_(None),
                    Mandant.company_name_normalized == "askb_anlagenservice",
                )
                .order_by(Mandant.updated_at.desc())
                .limit(1)
            ).scalar_one_or_none()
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
    sender_kinds = ("subunternehmer", "lieferant", "kunde", "kundenkontakt", "lieferantenkontakt")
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


__all__ = [
    "evaluate",
    "extract_invoice_date_with_evidence",
    "extract_invoice_number_hint",
    "extract_tax_id_with_evidence",
    "load_entity_master_prefill",
    "normalize_invoice_number_candidate",
    "resolve_invoice_currency",
    "resolve_mandant_recipient_contact_prefill",
]
