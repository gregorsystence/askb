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
    "subcontractor_timesheet": (
        "stundennachweise",
        "stundennachweis",
        "stundenzettel",
        "stundenliste",
        "stundenabrechnung",
        "timesheet",
        "godziny",
        "zeiterfassung",
        "arbeitszeiten",
        "karta pracy",
        "wykaz godzin",
    ),
    "customer_timesheet": (
        "customer timesheet",
        "timesheet customer",
        "kundenzeiten",
        "kundenstundenzettel",
    ),
    "su_scheine": (
        "su-schein",
        "su schein",
        "subunternehmer schein",
    ),
    "contract": (
        "vertrag",
        "rahmenvertrag",
        "vertragsnummer",
        "contract agreement",
        "umowa",
        "umowy",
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

_INVOICE_DOC_TYPES = frozenset({
    "invoice",
    "supplier_invoice",
    "subcontractor_invoice",
    "incoming_invoice",
    "eingangsrechnung",
})

_NON_INVOICE_FINANCIAL_TYPES = frozenset({
    "bank_statement",
    "purchase_order",
    "contract",
    "contract_attachment",
    "order_attachment",
})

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


_INVOICE_INFERENCE_BLOCKERS = (
    "rechnung",
    "invoice",
    "faktura",
    "rechnungsnummer",
    "rechnung nr",
    "invoice number",
    "numer faktury",
    "nabywca",
    "sprzedawca",
)


def _looks_like_invoice_document(blob: str) -> bool:
    low = str(blob or "").lower()
    if not low.strip():
        return False
    has_invoice_word = any(token in low for token in ("rechnung", "invoice", "faktura"))
    has_invoice_number = bool(
        re.search(
            r"(?:rechnungs(?:nummer|nr\.?|[-\s]?nr)|invoice(?:\s+number|\s+no\.?)?|faktura(?:\s+nr\.?)?|rechnung(?:\s+nummer)?|numer\s+faktury)\s*[:#\-]?\s*(?:fv\s*)?[0-9]{1,4}[./-][0-9]",
            low,
            flags=re.I,
        )
    )
    has_amount_cluster = len(re.findall(r"\b(?:netto|brutto|mwst|ust|vat|summe|razem)\b", low, flags=re.I)) >= 2
    return has_invoice_word and (has_invoice_number or has_amount_cluster)


def infer_classification_from_text(text: str | None) -> str | None:
    blob = str(text or "").lower()
    if not blob.strip():
        return None
    invoice_like = _looks_like_invoice_document(blob)
    for code in _INFERENCE_ORDER:
        if code == "tax_certificate" and invoice_like:
            continue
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
    invoice_like = _looks_like_invoice_document(blob)

    if code in {"contract", "contract_attachment"} and invoice_like:
        inferred = infer_classification_from_text(blob)
        if inferred and "invoice" in inferred:
            reasons.append(f"counter_validation:{code}_invoice_document->{inferred}")
            return inferred, reasons
        reasons.append(f"counter_validation:{code}_invoice_document->subcontractor_invoice")
        return "subcontractor_invoice", reasons

    if code in _NON_INVOICE_FINANCIAL_TYPES and invoice_like:
        if code == "bank_statement":
            reasons.append(f"counter_validation:{code}_invoice_document->subcontractor_invoice")
            return "subcontractor_invoice", reasons
        if code == "purchase_order":
            reasons.append(f"counter_validation:{code}_invoice_document->subcontractor_invoice")
            return "subcontractor_invoice", reasons
        inferred = infer_classification_from_text(blob)
        if inferred:
            reasons.append(f"counter_validation:{code}_invoice_document->{inferred}")
            return inferred, reasons
        reasons.append(f"counter_validation:{code}_invoice_document->subcontractor_invoice")
        return "subcontractor_invoice", reasons

    if code == "tax_certificate" and invoice_like:
        inferred = infer_classification_from_text(blob)
        if inferred and "invoice" in inferred:
            reasons.append(f"counter_validation:tax_certificate_invoice_document->{inferred}")
            return inferred, reasons
        reasons.append("counter_validation:tax_certificate_invoice_document->supplier_invoice")
        return "supplier_invoice", reasons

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


def pick_validated_doc_type(
    *,
    text: str | None,
    ordered_candidates: list[tuple[str | None, str, float | None]] | None = None,
) -> tuple[str | None, list[str], dict[str, str | list[str]]]:
    """Linear priority: validate each candidate; invoice-like docs prefer invoice types."""
    blob = str(text or "")
    reasons: list[str] = []
    validated: list[tuple[str, str, list[str]]] = []
    seen: set[str] = set()
    for raw_code, source, _confidence in ordered_candidates or []:
        code = normalize_doc_type_code(raw_code or "")
        if not code or code in seen:
            continue
        seen.add(code)
        validated_code, validation_reasons = validate_classification_candidate(code, text=blob)
        if not validated_code:
            reasons.extend(validation_reasons)
            continue
        validated.append((validated_code, source, validation_reasons))
        reasons.extend(validation_reasons)

    if not validated:
        return None, reasons, {"validated": [], "winner_source": ""}

    invoice_like = _looks_like_invoice_document(blob.lower())
    if invoice_like:
        for code, source, validation_reasons in validated:
            if code in _INVOICE_DOC_TYPES:
                reasons.append(f"linear_priority:invoice_like->{code}:{source}")
                return code, reasons, {
                    "validated": [entry[0] for entry in validated],
                    "winner_source": source,
                }
        inferred = "subcontractor_invoice"
        reasons.append(f"linear_priority:invoice_like_inferred->{inferred}")
        return inferred, reasons, {"validated": [entry[0] for entry in validated], "winner_source": "invoice_inference"}

    winner_code, winner_source, _ = validated[0]
    reasons.append(f"linear_priority:first_valid->{winner_code}:{winner_source}")
    return winner_code, reasons, {
        "validated": [entry[0] for entry in validated],
        "winner_source": winner_source,
    }


__all__ = [
    "infer_classification_from_text",
    "pick_validated_doc_type",
    "validate_classification_candidate",
]
