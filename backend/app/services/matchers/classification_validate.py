"""Gegenvalidierung for doc-type classification candidates."""
from __future__ import annotations

import re

from app.services.doc_type_registry import normalize_doc_type_code

_STANDALONE_WEAK_TERMS = frozenset({"bescheinigung", "certificate", "schein", "nachweis", "pass"})

# Candidate types that must be supported by domain-specific signals in document text.
_POSITIVE_SIGNALS: dict[str, tuple[str, ...]] = {
    "a1": (
        r"\ba1\b",
        "formular a1",
        "a1-bescheinigung",
        "a1 bescheinigung",
        "a1-formular",
        "formularz a1",
        "zaświadczenie a1",
        "zaswiadczenie a1",
        "certificate a1",
        "a1 certificate",
    ),
    "tax_certificate": (
        "steuerschuldnerschaft",
        "steuerbescheinigung",
        "steuerbescheid",
        "freistellungsbescheinigung",
        "bescheinigung in steuersachen",
        "umsatzsteuer-identifikationsnummer",
        "ust-id",
        "steuer-id",
        "§ 13b",
        "§13b",
        "13b ustg",
        "finanzamt",
        "urzad skarbowy",
        "urząd skarbowy",
        "zaświadczenie podatkowe",
        "vat-r",
        "zgłoszenie rejestracyjne",
    ),
    "welder_pass": (
        "schweißerpass",
        "schweisserpass",
        "schweißer",
        "schweisser",
        "spawacz",
        "welding certificate",
        "świadectwo spawacza",
    ),
    "lift_platform_license": (
        "hebebühne",
        "hebebuehne",
        "hubarbeitsbühne",
        "hubarbeitsbuehne",
        "arbeitsbühne",
        "arbeitsbuehne",
        "lift platform",
        "aerial work platform",
        "scissor lift",
        "podest ruchomy",
        "podnośnik",
    ),
    "forklift_license": (
        "staplerschein",
        "gabelstapler",
        "flurförderfahrzeug",
        "forklift",
        "wozek widlowy",
        "wózek widłowy",
    ),
    "first_aid_certificate": (
        "ersthelfer",
        "first aid",
        "pierwsza pomoc",
        "pierwszej pomocy",
    ),
    "insurance": (
        "versicherungsbestätigung",
        "haftpflichtversicherung",
        "haftpflicht",
        "ubezpieczenie",
        "insurance certificate",
    ),
    "trade_registration": (
        "ceidg",
        "centralnej ewidencji",
        "ewidencji i informacji o działalności",
        "ewidencji i informacji o dzialalnosci",
        "handelsregister",
        "gewerbeanmeldung",
    ),
}

# If candidate is A1 but document strongly signals another Schein domain, override.
_A1_COUNTER_OVERRIDE: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        (
            "steuerschuldnerschaft",
            "umsatzsteuer-identifikationsnummer",
            "steuerbescheinigung",
            "steuerbescheid",
            "freistellungsbescheinigung",
            "bescheinigung in steuersachen",
            "§ 13b",
            "§13b",
            "13b ustg",
            "finanzamt",
            "urzad skarbowy",
            "urząd skarbowy",
        ),
        "tax_certificate",
    ),
    (
        (
            "schweißerpass",
            "schweisserpass",
            "schweißer",
            "schweisser",
            "spawacz",
            "welding certificate",
        ),
        "welder_pass",
    ),
    (
        (
            "hebebühne",
            "hebebuehne",
            "hubarbeitsbühne",
            "hubarbeitsbuehne",
            "arbeitsbühne",
            "arbeitsbuehne",
            "lift platform",
            "podest ruchomy",
        ),
        "lift_platform_license",
    ),
    (
        (
            "staplerschein",
            "gabelstapler",
            "forklift",
            "wozek widlowy",
        ),
        "forklift_license",
    ),
)

_INFERENCE_ORDER: tuple[str, ...] = (
    "tax_certificate",
    "welder_pass",
    "lift_platform_license",
    "forklift_license",
    "first_aid_certificate",
    "insurance",
    "a1",
)

_A1_CODES = frozenset({"a1", "a1_certificate"})


def _signal_in_blob(signal: str, blob: str) -> bool:
    sig = str(signal or "").strip()
    if not sig:
        return False
    if sig.startswith(r"\b") or "(" in sig or "|" in sig:
        try:
            return bool(re.search(sig, blob, flags=re.IGNORECASE))
        except re.error:
            return sig.lower() in blob
    return sig.lower() in blob


def _has_positive_signal(code: str, blob: str) -> bool:
    canonical = normalize_doc_type_code(code)
    signals = _POSITIVE_SIGNALS.get(canonical)
    if not signals:
        return True
    return any(_signal_in_blob(signal, blob) for signal in signals)


def infer_classification_from_text(text: str | None) -> str | None:
    blob = str(text or "").lower()
    if not blob.strip():
        return None
    for code in _INFERENCE_ORDER:
        if _has_positive_signal(code, blob):
            return code
    return None


def validate_classification_candidate(
    candidate_code: str | None,
    *,
    text: str | None = None,
    matched_terms: list[str] | None = None,
) -> tuple[str | None, list[str]]:
    """Apply counter-validation; may replace weak or conflicting classifications."""
    code = normalize_doc_type_code(candidate_code or "")
    if not code or code == "other":
        return code or None, []

    blob = str(text or "").lower()
    reasons: list[str] = []
    terms = [str(t).strip().lower() for t in (matched_terms or []) if str(t).strip()]

    if terms and all(t in _STANDALONE_WEAK_TERMS for t in terms):
        reasons.append("standalone_weak_term_rejected")
        inferred = infer_classification_from_text(blob)
        if inferred:
            reasons.append(f"inferred_after_weak_reject:{inferred}")
            return inferred, reasons
        return None, reasons

    if code in _A1_CODES or normalize_doc_type_code(code) == "a1":
        for counter_terms, replacement in _A1_COUNTER_OVERRIDE:
            if any(term in blob for term in counter_terms):
                reasons.append(f"counter_validation:a1->{replacement}")
                return normalize_doc_type_code(replacement), reasons
        if blob and not _has_positive_signal("a1", blob):
            inferred = infer_classification_from_text(blob)
            if inferred and inferred != "a1":
                reasons.append(f"counter_validation:a1_missing_signal->{inferred}")
                return inferred, reasons
            reasons.append("counter_validation:a1_missing_signal")
            return inferred, reasons

    if blob and code in _POSITIVE_SIGNALS and not _has_positive_signal(code, blob):
        inferred = infer_classification_from_text(blob)
        if inferred and inferred != code:
            reasons.append(f"counter_validation:{code}_missing_signal->{inferred}")
            return inferred, reasons
        reasons.append(f"counter_validation:{code}_missing_signal")
        return None, reasons

    return code, reasons


__all__ = [
    "infer_classification_from_text",
    "validate_classification_candidate",
]
