"""Gegenvalidierung for doc-type classification candidates.

Reject weak or unsupported candidates — do not replace them with inferred types.
Doc-type winners come from buzzwords / evaluate_for_doctype / mail heuristics only.
"""
from __future__ import annotations

import re
from functools import lru_cache

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_value_buzzword import DocumentValueBuzzword
from app.services.doc_type_registry import normalize_doc_type_code

_STANDALONE_WEAK_TERMS = frozenset({"bescheinigung", "certificate", "schein", "nachweis", "pass"})

_REQUIRED_FIELD_PREFIX = "doc_type_required_"

# Legacy fallback until DB rows exist (mirrored by migrate_positive_signals_to_buzzwords.py).
_POSITIVE_SIGNALS: dict[str, tuple[str, ...]] = {
    "a1": (
        # Precise A1-only phrases — none appear in any commercial invoice.
        # DB rows (doc_type_required_a1) are the authoritative SoT; this
        # code-fallback is only active when the DB returns no rows at all.
        # The bare r"\ba1\b" has been removed: it was the root cause of
        # invoices incorrectly passing the A1 required-gate.
        r"\b883/2004\b",
        r"\b987/2009\b",
        r"zus\.pl/a1",
        r"zabezpieczenia społecznego",
        r"zabezpieczenia spolecznego",
        r"ustawodawstwie dotycz\w+",
        r"koordynacja systemów zabezpieczenia społecznego",
        r"koordynacja systemow zabezpieczenia spolecznego",
        r"zakład ubezpieczeń społecznych",
        r"zaklad ubezpieczen spolecznych",
        r"coordination of social security systems",
        r"the validity of the a1 certificate",
        r"portable document a1",
        r"koordinierung der systeme der sozialen sicherheit",
        # Short explicit A1 phrases (kept, these are already precise):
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
        # A customer-sent Stundennachweis uses the same German/Polish vocabulary as a
        # subcontractor one; share the terms so the allowed_entity_kinds remap validates.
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

_INFERENCE_ORDER: tuple[str, ...] = (
    "tax_certificate",
    "welder_pass",
    "lift_platform_license",
    "forklift_license",
    "first_aid_certificate",
    "insurance",
    "a1",
)

_INVOICE_NUMBER_PATTERN = re.compile(
    r"(?:rechnungs(?:nummer|nr\.?|[-\s]?nr)|invoice(?:\s+number|\s+no\.?)?|"
    r"faktura(?:\s+(?:nr\.?|numer))?|rechnung(?:\s+nummer)?|numer\s+faktury|rachunek(?:\s+(?:nr\.?|numer))?)\s*[:#\-]?\s*"
    r"(?:fv\s*)?[0-9]{1,4}[./-][0-9]{1,2}(?:[./-][0-9]{1,4})?",
    re.IGNORECASE,
)
_INVOICE_FILENAME_NUMBER_PATTERN = re.compile(
    r"\bfaktura[-_\s]+[0-9]{1,4}[./-][0-9]{1,2}(?:[./-][0-9]{1,4})?\b",
    re.IGNORECASE,
)
_INVOICE_AMOUNT_LABELS = (
    "netto",
    "brutto",
    "mwst",
    "ust",
    "vat",
    "summe",
    "razem",
    "wartość",
    "wartosc",
    "kwota",
    "do zapłaty",
    "do zaplaty",
    "betrag",
    "gesamtbetrag",
)
_CURRENCY_AMOUNT_PATTERN = re.compile(
    r"\d[\d\s.,]{2,}\s*(?:eur|pln|€|zł|zl)\b",
    re.IGNORECASE,
)
_INVOICE_WORD_PATTERN = re.compile(
    r"\b(?:rechnung|invoice|faktur(?:a|e|ę|y)|beleg)\b",
    re.IGNORECASE,
)
_RACHUNEK_WORD_PATTERN = re.compile(r"\brachun(?:ek|ku)\b", re.IGNORECASE)
_RACHUNEK_EXCLUDE_PATTERN = re.compile(
    r"(?:na\s+w[l\u0142]asny\s+rachunek|dzia[lł]alno[śćsc]\s+na\s+w[l\u0142]asny\s+rachunek|osoba\s+prowadz[aą]ca\s+dzia[lł]alno[śćsc]\s+na\s+w[l\u0142]asny\s+rachunek|rachun(?:ek|ku)\s+bankow|numer\s+rachunku|nr\s+rachunku)",
    re.IGNORECASE,
)
_IBAN_PATTERN = re.compile(r"\b[A-Z]{2}\d{2}[\dA-Z]{4,30}\b")


def _has_iban(blob: str) -> bool:
    """Return True if the text contains what looks like an IBAN.

    Subcontractor A1 forms never contain IBANs; invoices almost always do.
    """
    return bool(_IBAN_PATTERN.search(blob.upper()))


_A1_STRONG_SIGNAL_PATTERNS = (
    # Explicit A1 form/certificate phrases
    r"\bformular\s*a1\b",
    r"\ba1[-\s]?bescheinigung\b",
    r"\ba1[-\s]?formular\b",
    r"\bformularz\s*a1\b",
    r"\bzaświadczenie\s*a1\b",
    r"\bzaswiadczenie\s*a1\b",
    r"\ba1\s+certificate\b",
    r"\bcertificate\s+a1\b",
    r"\bportable\s+document\s+a1\b",
    r"\bpd\s*a1\b",
    r"\bsozialversicher\w*.*\ba1\b",
    r"\bubezpiecze\w*.*\ba1\b",
    # EU regulation references — only on genuine A1 forms, never on invoices
    r"\b883/2004\b",
    r"\b987/2009\b",
    # ZUS (Polish social-insurance authority) A1 validation URL
    r"zus\.pl/a1",
    # Social-security coordination phrases (PL / DE / EN)
    r"zabezpieczenia społecznego",
    r"zabezpieczenia spolecznego",
    r"ustawodawstwie dotycz\w+",
    r"koordynacja systemów zabezpieczenia społecznego",
    r"koordynacja systemow zabezpieczenia spolecznego",
    r"zakład ubezpieczeń społecznych",
    r"zaklad ubezpieczen spolecznych",
    r"coordination of social security systems",
    r"the validity of the a1 certificate",
    r"koordinierung der systeme der sozialen sicherheit",
    r"bescheinigung über die\b.*\brechtsvorschriften",
    r"bescheinigung uber die\b.*\brechtsvorschriften",
)
_INVOICE_PARTY_MARKERS = ("sprzedawca", "nabywca", "verkäufer", "verkaeufer", "auftraggeber")
_ADDRESS_BLOCK_MARKERS = (
    "straße",
    "strasse",
    "ul.",
    "heidestraße",
    "heidestrasse",
    "plz",
    "ort der leistungserbringung",
)
_INVOICE_TAX_MARKERS = ("13b", "§ 13b", "§13b", "reverse charge")


def _code_from_required_field_key(field_key: str) -> str:
    key = str(field_key or "").strip().lower()
    if not key.startswith(_REQUIRED_FIELD_PREFIX):
        return ""
    return normalize_doc_type_code(key[len(_REQUIRED_FIELD_PREFIX) :])


def load_required_signal_rows(db: Session) -> tuple[tuple[str, str, bool], ...]:
    rows = db.execute(
        select(
            DocumentValueBuzzword.field_key,
            DocumentValueBuzzword.pattern,
            DocumentValueBuzzword.is_regex,
        )
        .where(
            DocumentValueBuzzword.deleted_at.is_(None),
            DocumentValueBuzzword.is_active.is_(True),
            DocumentValueBuzzword.field_key.like(f"{_REQUIRED_FIELD_PREFIX}%"),
        )
    ).all()
    return tuple(
        (str(field_key), str(pattern), bool(is_regex))
        for field_key, pattern, is_regex in rows
    )


@lru_cache(maxsize=1)
def _positive_signals_from_rows(rows: tuple[tuple[str, str, bool], ...]) -> dict[str, tuple[str, ...]]:
    grouped: dict[str, list[str]] = {}
    for field_key, pattern, _is_regex in rows:
        code = _code_from_required_field_key(field_key)
        if not code:
            continue
        grouped.setdefault(code, []).append(pattern)
    return {code: tuple(patterns) for code, patterns in grouped.items()}


def positive_signals_for_db(db: Session | None) -> dict[str, tuple[str, ...]]:
    if db is None:
        return dict(_POSITIVE_SIGNALS)
    rows = load_required_signal_rows(db)
    if not rows:
        return dict(_POSITIVE_SIGNALS)
    db_signals = _positive_signals_from_rows(rows)
    merged = dict(_POSITIVE_SIGNALS)
    merged.update(db_signals)
    return merged


def clear_required_signal_cache() -> None:
    _positive_signals_from_rows.cache_clear()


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


def _has_positive_signal(code: str, blob: str, *, db: Session | None = None) -> bool:
    canonical = normalize_doc_type_code(code)
    signals_map = positive_signals_for_db(db)
    signals = signals_map.get(canonical)
    if not signals:
        return True
    return any(_signal_in_blob(signal, blob) for signal in signals)


def _normalize_invoice_blob(blob: str) -> str:
    return re.sub(r"\s+", " ", str(blob or "").lower().replace("\n", " ")).strip()


def _looks_like_invoice_document(blob: str) -> bool:
    normalized = _normalize_invoice_blob(blob)
    if not normalized:
        return False
    has_invoice_word = bool(_INVOICE_WORD_PATTERN.search(normalized))
    if not has_invoice_word:
        # Polish "rachunek" can mean invoice OR bank/account phrase. Evaluate each occurrence in a
        # local context window instead of globally rejecting the whole document.
        if not _has_rachunek_invoice_label(normalized):
            return False
    has_invoice_number = bool(
        _INVOICE_NUMBER_PATTERN.search(normalized)
        or _INVOICE_FILENAME_NUMBER_PATTERN.search(normalized)
    )
    amount_hits = re.findall(
        rf"\b(?:{'|'.join(_INVOICE_AMOUNT_LABELS)})\b",
        normalized,
        flags=re.I,
    )
    has_amount_cluster = len(amount_hits) >= 2 or (
        len(amount_hits) >= 1 and bool(_CURRENCY_AMOUNT_PATTERN.search(normalized))
    )
    polish_invoice_party = ("sprzedawca" in normalized and "nabywca" in normalized) or (
        "nip" in normalized and ("sprzedawca" in normalized or "nabywca" in normalized)
    )
    has_iban = _has_iban(normalized)
    return has_invoice_number or has_amount_cluster or polish_invoice_party or has_iban


def _has_invoice_structural_markers(blob: str) -> bool:
    normalized = _normalize_invoice_blob(blob)
    if not normalized:
        return False
    has_invoice_number = bool(_INVOICE_NUMBER_PATTERN.search(normalized))
    amount_hits = re.findall(
        rf"\b(?:{'|'.join(_INVOICE_AMOUNT_LABELS)})\b",
        normalized,
        flags=re.I,
    )
    has_amount_cluster = len(amount_hits) >= 2 or (
        len(amount_hits) >= 1 and bool(_CURRENCY_AMOUNT_PATTERN.search(normalized))
    )
    has_party_markers = any(marker in normalized for marker in _INVOICE_PARTY_MARKERS)
    has_address_markers = any(marker in normalized for marker in _ADDRESS_BLOCK_MARKERS)
    has_tax_marker = any(marker in normalized for marker in _INVOICE_TAX_MARKERS)
    if has_invoice_number and (has_amount_cluster or has_party_markers):
        return True
    if has_party_markers and has_amount_cluster:
        return True
    if has_tax_marker and has_amount_cluster:
        return True
    if has_address_markers and has_amount_cluster and has_invoice_number:
        return True
    return False


def _has_rachunek_invoice_label(blob: str) -> bool:
    matches = list(_RACHUNEK_WORD_PATTERN.finditer(blob or ""))
    if not matches:
        return False
    for match in matches:
        start = max(0, match.start() - 80)
        end = min(len(blob), match.end() + 80)
        window = blob[start:end]
        if not _RACHUNEK_EXCLUDE_PATTERN.search(window):
            return True
    return False


def _has_strong_a1_marker(blob: str) -> bool:
    normalized = _normalize_invoice_blob(blob)
    if not normalized:
        return False
    return any(bool(re.search(pattern, normalized, flags=re.IGNORECASE)) for pattern in _A1_STRONG_SIGNAL_PATTERNS)


# Vocabulary that is exclusive to each schein type and never appears on invoices.
# Used to protect already-classified schein attachments from being overridden to
# invoice when the email subject contains invoice buzzwords like "Rechnung".
_SCHEIN_STRONG_SIGNALS: dict[str, tuple[str, ...]] = {
    "stapler_certificate": ("staplerschein", "flurförderfahrzeug", "gabelstapler", "wózek widłowy"),
    "forklift_license":    ("staplerschein", "flurförderfahrzeug", "gabelstapler", "wózek widłowy"),
    "lift_certificate":    ("hebebühne", "hebebuehne", "arbeitsbühne", "podest ruchomy"),
    "lift_platform_license": ("hebebühne", "hebebuehne", "arbeitsbühne", "podest ruchomy"),
    "welder_certificate":  ("schweisserpass", "schweißerpass", "świadectwo spawacza", "welding certificate"),
    "welder_pass":         ("schweisserpass", "schweißerpass", "świadectwo spawacza"),
    "insurance_certificate": ("versicherungsbestätigung", "haftpflichtversicherung", "betriebshaftpflicht"),
    "insurance":           ("versicherungsbestätigung", "haftpflichtversicherung", "betriebshaftpflicht"),
    "tax_certificate":     ("freistellungsbescheinigung", "bescheinigung in steuersachen", "zaświadczenie podatkowe"),
    "first_aid_certificate": ("erste-hilfe", "ersthelfer", "first aid certificate"),
    "trade_registration":  ("ceidg", "centralnej ewidencji", "handelsregister-auszug"),
}


def _has_strong_schein_doc_marker(blob: str, schein_code: str) -> bool:
    """Return True when *blob* contains vocabulary exclusive to *schein_code*.

    Guards schein attachments against being overridden to invoice when the
    email subject contains invoice buzzwords such as "Rechnung".  A1 is
    handled by the dedicated ``_has_strong_a1_marker``; other schein types
    use the vocabulary table above.
    """
    normalized = _normalize_invoice_blob(blob)
    if not normalized:
        return False
    code = str(schein_code or "").lower().strip()
    if code in {"a1", "a1_certificate"}:
        return _has_strong_a1_marker(blob)
    signals = _SCHEIN_STRONG_SIGNALS.get(code, ())
    return any(sig.lower() in normalized for sig in signals)


def infer_classification_from_text(text: str | None, *, db: Session | None = None) -> str | None:
    """Fallback helper when no candidate exists — not used to replace validated candidates."""
    blob = str(text or "").lower()
    if not blob.strip():
        return None
    invoice_like = _looks_like_invoice_document(blob)
    for code in _INFERENCE_ORDER:
        if code == "tax_certificate" and invoice_like:
            continue
        if _has_positive_signal(code, blob, db=db):
            return code
    return None


def validate_classification_candidate(
    candidate_code: str | None,
    *,
    text: str | None = None,
    matched_terms: list[str] | None = None,
    db: Session | None = None,
) -> tuple[str | None, list[str]]:
    """Reject weak candidates. Never substitute a different doc type."""
    code = normalize_doc_type_code(candidate_code or "")
    if not code or code == "other":
        return code or None, []

    blob = str(text or "").lower()
    reasons: list[str] = []
    terms = [str(t).strip().lower() for t in (matched_terms or []) if str(t).strip()]

    if terms and all(t in _STANDALONE_WEAK_TERMS for t in terms):
        reasons.append("standalone_weak_term_rejected")
        return None, reasons

    # A1 must have explicit A1-form markers. A bare "A1" token is too weak and caused invoice
    # false-positives in production.
    if blob and code in {"a1", "a1_certificate"}:
        if not _has_strong_a1_marker(blob):
            reasons.append("counter_validation:a1_missing_strong_marker")
        if _looks_like_invoice_document(blob):
            reasons.append("counter_validation:a1_invoice_conflict")
        if _has_invoice_structural_markers(blob):
            reasons.append("counter_validation:a1_invoice_structure_conflict")
        if _has_iban(blob):
            reasons.append("counter_validation:a1_has_iban_payment_signal")
        if reasons:
            return None, reasons

    if blob and code in positive_signals_for_db(db) and not _has_positive_signal(code, blob, db=db):
        reasons.append(f"counter_validation:{code}_missing_signal")
        return None, reasons

    return code, reasons


def pick_validated_doc_type(
    *,
    text: str | None,
    ordered_candidates: list[tuple[str | None, str, float | None]] | None = None,
    db: Session | None = None,
) -> tuple[str | None, list[str], dict[str, str | list[str]]]:
    """Return the first candidate that survives validation — no type substitution."""
    blob = str(text or "")
    reasons: list[str] = []
    validated: list[tuple[str, str, list[str]]] = []
    seen: set[str] = set()
    for raw_code, source, _confidence in ordered_candidates or []:
        code = normalize_doc_type_code(raw_code or "")
        if not code or code in seen:
            continue
        seen.add(code)
        validated_code, validation_reasons = validate_classification_candidate(code, text=blob, db=db)
        if not validated_code:
            reasons.extend(validation_reasons)
            continue
        validated.append((validated_code, source, validation_reasons))
        reasons.extend(validation_reasons)

    if not validated:
        return None, reasons, {"validated": [], "winner_source": ""}

    winner_code, winner_source, _ = validated[0]
    reasons.append(f"linear_priority:first_valid->{winner_code}:{winner_source}")
    return winner_code, reasons, {
        "validated": [entry[0] for entry in validated],
        "winner_source": winner_source,
    }


_TIMESHEET_FAMILY = ("customer_timesheet", "subcontractor_timesheet")
_INVOICE_FAMILY = ("supplier_invoice", "subcontractor_invoice")

# Signale die auf polnische Subunternehmer-Rechnungen hinweisen.
# Wenn diese im Dokumenttext gefunden werden, wird das Remap
# subcontractor_invoice → supplier_invoice unterbunden.
_POLISH_SUBCONTRACTOR_SIGNAL_RE = re.compile(
    r'\bNIP\b|\bREGON\b|\bfaktura\b|\bfaktur[ęe]\b'
    r'|\bsprzedawca\b|\bnabywca\b'
    r'|(?<!\w)ul\.\s+\w'
    r'|\b\d{3}-\d{3}-\d{2}-\d{2}\b',  # NIP-Format XX-XXX-XX-XX
    re.IGNORECASE,
)

_ENTITY_KIND_SYNONYMS = {
    "customer": "kunde",
    "kundenkontakt": "kunde",
    "contractor": "subunternehmer",
    "subunternehmerkontakt": "subunternehmer",
    "supplier": "lieferant",
    "lieferantenkontakt": "lieferant",
    "mandantkontakt": "mandant",
    "finanzamtkontakt": "finanzamt",
}


def _normalize_entity_kind_for_gate(entity_kind: str | None) -> str:
    ek = str(entity_kind or "").strip().lower()
    return _ENTITY_KIND_SYNONYMS.get(ek, ek)


def _allowed_entity_kinds_for_code(db: Session | None, code: str) -> set[str]:
    if db is None or not code:
        return set()
    try:
        from app.models.document import DocumentType

        row = db.execute(
            select(DocumentType.allowed_entity_kinds).where(DocumentType.code == code).limit(1)
        ).scalar_one_or_none()
    except Exception:
        return set()
    return {_normalize_entity_kind_for_gate(a) for a in (row or []) if str(a or "").strip()}


def apply_allowed_entity_kind_gate(
    db: Session | None,
    code: str | None,
    entity_kind: str | None,
    document_text: str = "",
) -> tuple[str | None, list[str]]:
    """Gate a doc-type candidate against document_types.allowed_entity_kinds.

    Additive and conservative: when the matched entity kind is not authorized for the candidate
    doc type, attempt a same-family remap (invoice family or timesheet family) to the variant
    the entity IS authorized for. If no safe remap exists, the original code is kept (never
    blocked) with a diagnostic flag. Doc types without an allowed_entity_kinds restriction are
    passed through.
    """
    code_n = normalize_doc_type_code(code or "")
    ek = _normalize_entity_kind_for_gate(entity_kind)
    if not code_n or not ek or db is None:
        return code, []
    allowed = _allowed_entity_kinds_for_code(db, code_n)
    if not allowed or ek in allowed:
        return code, []
    # Invoice family remap: supplier_invoice ↔ subcontractor_invoice
    # e.g. supplier_invoice + subunternehmer → subcontractor_invoice (and vice versa)
    if code_n in _INVOICE_FAMILY:
        # Content-Guard: Polnische Subunternehmer-Signale im Dokumenttext verhindern
        # das Remap von subcontractor_invoice → supplier_invoice.
        if (
            code_n == "subcontractor_invoice"
            and ek in {"lieferant", "lieferantenkontakt"}
            and document_text
            and _POLISH_SUBCONTRACTOR_SIGNAL_RE.search(document_text)
        ):
            return code, ["invoice_family_content_guard:polish_subcontractor"]
        for alt in _INVOICE_FAMILY:
            if alt == code_n:
                continue
            if ek in _allowed_entity_kinds_for_code(db, alt):
                return alt, [f"allowed_entity_kind_remap:{code_n}->{alt}"]
        return code, [f"allowed_entity_kind_mismatch:{code_n}:{ek}"]
    if code_n in _TIMESHEET_FAMILY:
        for alt in _TIMESHEET_FAMILY:
            if alt == code_n:
                continue
            if ek in _allowed_entity_kinds_for_code(db, alt):
                return alt, [f"allowed_entity_kind_remap:{code_n}->{alt}"]
        family_remap = "customer_timesheet" if ek in {"kunde", "mandant"} else "subcontractor_timesheet"
        if family_remap != code_n:
            return family_remap, [f"allowed_entity_kind_family_remap:{code_n}->{family_remap}"]
    return code, [f"allowed_entity_kind_mismatch:{code_n}:{ek}"]


__all__ = [
    "apply_allowed_entity_kind_gate",
    "clear_required_signal_cache",
    "infer_classification_from_text",
    "load_required_signal_rows",
    "pick_validated_doc_type",
    "positive_signals_for_db",
    "validate_classification_candidate",
    "_looks_like_invoice_document",
]
