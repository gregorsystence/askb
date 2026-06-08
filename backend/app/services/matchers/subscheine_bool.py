"""Subscheine / Pässe / Nachweise / Zertifikate Bool/Heuristik matcher.

This module covers all "Scheine" (Stapler, Hebebühne, Schweisserpass, A1,
Versicherung, Steuerbescheinigung) for contractor onboarding. It explicitly
does NOT replace the existing SharePoint-driven document import flow; instead
it provides a uniform Boolean evaluation contract so the mailstage pipeline
can route subscheine attachments through the same Decision/Contract shape as
invoices.

Knots:
    1. text_available
    2. cert_type_detected
    3. valid_from_detected
    4. valid_until_detected
    5. reference_no_detected
    6. is_replacement_of_existing
    7. expiry_in_future
"""
from __future__ import annotations

import re

from app.services.doc_type_registry import normalize_doc_type_code
from app.services.matchers.classification_validate import validate_classification_candidate
from app.services.matchers.types import Decision, InputContext


_CERT_TYPE_TO_DOC_CODE: dict[str, str] = {
    "a1_certificate": "a1",
    "stapler_certificate": "forklift_license",
    "lift_certificate": "lift_platform_license",
    "welder_certificate": "welder_pass",
    "insurance_certificate": "insurance",
    "tax_certificate": "tax_certificate",
    "first_aid_certificate": "first_aid_certificate",
    "trade_registration": "trade_registration",
}

_DOC_CODE_TO_CERT_TYPE: dict[str, str] = {
    "a1": "a1_certificate",
    "forklift_license": "stapler_certificate",
    "lift_platform_license": "lift_certificate",
    "welder_pass": "welder_certificate",
    "insurance": "insurance_certificate",
    "tax_certificate": "tax_certificate",
    "first_aid_certificate": "first_aid_certificate",
    "trade_registration": "trade_registration",
}

_A1_FAST_SIGNALS: frozenset[str] = frozenset({
    "formularz a1",
    "formular a1",
    "zaświadczenie a1",
    # reversed order as found in ZUS-issued certificates: "A1 Zaświadczenie o ustawodawstwie"
    "a1 zaświadczenie",
    "zaświadczenie o ustawodawstwie",
    # unique ZUS identifiers — never appear on invoices or other documents
    "www.zus.pl/a1",
    "zus/dp-a/",
    "zakład ubezpieczeń społecznych",
    "koordynacja systemów zabezpieczenia społecznego",
})

_CERT_TYPE_LABELS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("a1_certificate", (
        "a1-bescheinigung",
        "a1 bescheinigung",
        "formularz a1",
        "a1-formular",
        "formular a1",
        "certificate a1",
        "zaświadczenie a1",
        # reversed order as in ZUS-issued documents
        "a1 zaświadczenie",
        "zaświadczenie o ustawodawstwie",
        # unique ZUS / EU-coordination identifiers
        "www.zus.pl/a1",
        "zus/dp-a/",
        "zakład ubezpieczeń społecznych",
        "koordynacja systemów zabezpieczenia społecznego",
    )),
    ("stapler_certificate", ("staplerschein", "flurförderfahrzeug", "gabelstapler", "fork lift", "wózek widłowy")),
    ("lift_certificate", ("hebebühne", "hebebuehne", "hebebuehnenpass", "hebebühnenpass", "hebebuehnenschein", "hebebühnenschein", "arbeitsbühne", "podest ruchomy", "aerial work platform", "scissor lift", "podnośnik")),
    ("welder_certificate", ("schweisserpass", "schweißerpass", "świadectwo spawacza", "welding certificate")),
    ("insurance_certificate", ("versicherung", "versicherungsbestätigung", "haftpflicht", "ubezpieczenie", "insurance certificate")),
    ("tax_certificate", ("steuerbescheinigung", "steuerschuldnerschaft", "freistellungsbescheinigung", "bescheinigung in steuersachen", "zaświadczenie podatkowe", "tax certificate", "§13b", "§ 13b", "vat-r (18)", "vat-r")),
    ("first_aid_certificate", ("ersthelfer", "first aid", "pierwsza pomoc", "pierwszej pomocy")),
    ("trade_registration", ("ceidg", "ewidencji i informacji o działalności", "centralnej ewidencji", "handelsregister", "gewerbeanmeldung", "trade registration")),
)

_ISSUE_DATE_LABELS = (
    "ausgestellt am",
    "ausstellungsdatum",
    "issue date",
    "data wystawienia",
    "wystawiono",
)
_VALID_FROM_LABELS = (
    "gültig ab",
    "gültig von",
    "gültig vom",
    "valid from",
    "ważne od",
    "data rozpoczęcia",
    "data rozpoczecia",
    "data wydania",
    "wydano",
)
_VALID_UNTIL_LABELS = (
    "gültig bis",
    "ablauf",
    "ablaufdatum",
    "valid until",
    "ważne do",
    "expiry date",
    "data ważności",
    "data zakończenia",
    "data zakonczenia",
)
_A1_SECTION_FROM = re.compile(
    r"2\.2\s*data\s+rozpocz[eę]cia[^\d]{0,24}(\d{4}[./-]\d{2}[./-]\d{2})",
    re.IGNORECASE,
)
_A1_SECTION_UNTIL = re.compile(
    r"2\.3\s*data\s+zako[nń]czenia[^\d]{0,24}(\d{4}[./-]\d{2}[./-]\d{2})",
    re.IGNORECASE,
)
_A1_ISSUE_SECTION = re.compile(
    r"6\.10\s*data[^\d]{0,12}(\d{4}[./-]\d{2}[./-]\d{2})",
    re.IGNORECASE,
)
_REF_NO_LABELS = (
    "nr.",
    "nummer",
    "schein-nr",
    "scheinnummer",
    "certificate no",
    "reference no",
    "numer",
)

_DATE_PATTERN = re.compile(r"\b(\d{2})[./-](\d{2})[./-](\d{4})\b")
_ISO_DATE_PATTERN = re.compile(r"\b(\d{4})[./-](\d{2})[./-](\d{2})\b")
_WELDER_FILENAME_FROM = re.compile(
    r"(\d{4}-\d{2}-\d{2})_.*(?:schweisserpass|schweißerpass|schweisser|spawac)",
    re.IGNORECASE,
)

# Matcher cert_type codes and doc_type codes that never carry an expiry date.
CERT_TYPES_NO_EXPIRY = frozenset({"lift_certificate"})
DOC_TYPE_CODES_NO_EXPIRY = frozenset({"lift_platform_license", "lift_certificate", "trade_registration"})


def _has_text(ctx: InputContext) -> bool:
    body = (ctx.text_german or ctx.text_original or "").strip()
    return len(body) > 0


def _label_in_text(text: str, labels: tuple[str, ...]) -> str | None:
    lower = text.lower()
    for label in labels:
        if label in lower:
            return label
    return None


def _extract_labeled_date(text: str, labels: tuple[str, ...]) -> str | None:
    lower = text.lower()
    for label in labels:
        idx = lower.find(label)
        if idx < 0:
            continue
        snippet = text[idx : idx + 80]
        match = _DATE_PATTERN.search(snippet) or _ISO_DATE_PATTERN.search(snippet)
        if match:
            if len(match.groups()) == 3 and len(match.group(1)) == 4:
                return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
            return f"{match.group(3)}-{match.group(2)}-{match.group(1)}"
    return None


def _extract_reference_no(text: str) -> str | None:
    lower = text.lower()
    for label in _REF_NO_LABELS:
        idx = lower.find(label)
        if idx < 0:
            continue
        snippet = text[idx : idx + 60].split("\n", 1)[0]
        cleaned = re.sub(rf"(?i){re.escape(label)}\s*", "", snippet).strip(" :.-")
        if cleaned:
            return cleaned[:64]
    return None


def _normalize_iso_date(raw: str) -> str | None:
    text = str(raw or "").strip()
    if not text:
        return None
    match = _ISO_DATE_PATTERN.search(text) or _DATE_PATTERN.search(text)
    if not match:
        return None
    if len(match.groups()) == 3 and len(match.group(1)) == 4:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    return f"{match.group(3)}-{match.group(2)}-{match.group(1)}"


def _extract_a1_section_dates(text: str) -> tuple[str | None, str | None, str | None]:
    valid_from = None
    valid_until = None
    issue_date = None
    from_match = _A1_SECTION_FROM.search(text)
    if from_match:
        valid_from = _normalize_iso_date(from_match.group(1))
    until_match = _A1_SECTION_UNTIL.search(text)
    if until_match:
        valid_until = _normalize_iso_date(until_match.group(1))
    issue_match = _A1_ISSUE_SECTION.search(text)
    if issue_match:
        issue_date = _normalize_iso_date(issue_match.group(1))
    return valid_from, valid_until, issue_date


def _is_a1_fast_match(lower: str, locked_a1: bool = False) -> bool:
    """Return True when the text contains any unambiguous A1 signal."""
    return locked_a1 or any(sig in lower for sig in _A1_FAST_SIGNALS)


def _detect_cert_type(text: str, *, doc_type_code: str | None = None) -> tuple[str | None, str | None]:
    lower = text.lower()
    locked_a1 = normalize_doc_type_code(doc_type_code or "") == "a1"
    if _is_a1_fast_match(lower, locked_a1):
        return "a1_certificate", "a1_form"
    if "ceidg" in lower or "centralnej ewidencji" in lower:
        code = _CERT_TYPE_TO_DOC_CODE.get("trade_registration", "trade_registration")
        validated, _reasons = validate_classification_candidate(
            code,
            text=lower,
            matched_terms=["ceidg"],
        )
        if validated:
            return "trade_registration", "ceidg"
    if "vat-r" in lower and "zgłoszenie rejestracyjne" in lower:
        code = _CERT_TYPE_TO_DOC_CODE.get("tax_certificate", "tax_certificate")
        validated, _reasons = validate_classification_candidate(
            code,
            text=lower,
            matched_terms=["vat-r"],
        )
        if validated:
            return "tax_certificate", "vat-r"
    for code, labels in _CERT_TYPE_LABELS:
        if code == "insurance_certificate" and _is_a1_fast_match(lower, locked_a1):
            continue
        for label in labels:
            if label not in lower:
                continue
            doc_code = _CERT_TYPE_TO_DOC_CODE.get(code, code)
            validated, _reasons = validate_classification_candidate(
                doc_code,
                text=lower,
                matched_terms=[label],
            )
            if validated:
                return _DOC_CODE_TO_CERT_TYPE.get(validated, code), label
    return None, None


def infer_subscheine_doc_type(text: str | None) -> tuple[str | None, list[str]]:
    """Return canonical doc-type code from subscheine heuristics + Gegenvalidierung."""
    cert_type, hit_label = _detect_cert_type(str(text or ""))
    if not cert_type:
        return None, []
    doc_code = normalize_doc_type_code(_CERT_TYPE_TO_DOC_CODE.get(cert_type, cert_type))
    validated, reasons = validate_classification_candidate(
        doc_code,
        text=str(text or ""),
        matched_terms=[hit_label] if hit_label else None,
    )
    return validated, reasons


def evaluate(ctx: InputContext) -> Decision:
    decision = Decision(doc_type_code=ctx.doc_type_code or "subschein")
    text = ctx.text_german or ctx.text_original or ""
    has_text = _has_text(ctx)
    decision.add_node(
        name="text_available",
        value=has_text,
        reason_code="text_available_ok" if has_text else "text_missing",
        confidence=1.0 if has_text else 0.0,
    )

    cert_type, hit_label = _detect_cert_type(text, doc_type_code=ctx.doc_type_code)
    locked_code = normalize_doc_type_code(ctx.doc_type_code or "")
    if locked_code in {
        "a1",
        "welder_pass",
        "forklift_license",
        "lift_platform_license",
        "insurance",
        "tax_certificate",
        "first_aid_certificate",
        "trade_registration",
    }:
        cert_type = _DOC_CODE_TO_CERT_TYPE.get(locked_code, locked_code)
        hit_label = f"locked_doc_type:{locked_code}"
    decision.add_node(
        name="cert_type_detected",
        value=bool(cert_type),
        reason_code=f"cert_type_label_match:{cert_type}" if cert_type else "cert_type_label_missing",
        confidence=0.9 if cert_type else 0.0,
        detail=hit_label,
    )
    if cert_type:
        decision.accepted_fields["cert_type"] = cert_type

    issue_date = _extract_labeled_date(text, _ISSUE_DATE_LABELS)
    valid_from = _extract_labeled_date(text, _VALID_FROM_LABELS)
    expiry_date = _extract_labeled_date(text, _VALID_UNTIL_LABELS)
    a1_from, a1_until, a1_issue = _extract_a1_section_dates(text)
    valid_from = valid_from or a1_from
    expiry_date = expiry_date or a1_until
    issue_date = issue_date or a1_issue
    if not valid_from and ctx.attachment_filename:
        filename_from = _WELDER_FILENAME_FROM.search(str(ctx.attachment_filename))
        if filename_from:
            valid_from = _normalize_iso_date(filename_from.group(1))
    reference_no = _extract_reference_no(text)
    skip_expiry = (
        cert_type in CERT_TYPES_NO_EXPIRY
        or str(ctx.doc_type_code or "").strip().lower() in DOC_TYPE_CODES_NO_EXPIRY
    )
    if issue_date:
        decision.accepted_fields["issue_date"] = issue_date
    if valid_from:
        decision.accepted_fields["valid_from"] = valid_from
    if expiry_date and not skip_expiry:
        decision.accepted_fields["expiry_date"] = expiry_date
        decision.accepted_fields["valid_until"] = expiry_date
    if reference_no:
        decision.accepted_fields["schein_number"] = reference_no
        decision.accepted_fields["reference_no"] = reference_no

    valid_from_hit = _label_in_text(text, _VALID_FROM_LABELS)
    valid_until_hit = _label_in_text(text, _VALID_UNTIL_LABELS)
    date_pattern_hit = bool(_DATE_PATTERN.search(text) or _ISO_DATE_PATTERN.search(text))
    decision.add_node(
        name="valid_from_detected",
        value=bool(valid_from_hit and date_pattern_hit),
        reason_code=(
            "valid_from_label_match" if valid_from_hit else "valid_from_label_missing"
        ),
        confidence=0.7 if valid_from_hit else 0.0,
        detail=valid_from_hit,
    )
    if skip_expiry:
        decision.add_node(
            name="valid_until_detected",
            value=False,
            reason_code="expiry_not_applicable_doc_type",
            confidence=1.0,
            detail=valid_until_hit,
        )
    else:
        decision.add_node(
            name="valid_until_detected",
            value=bool(valid_until_hit and date_pattern_hit),
            reason_code=(
                "valid_until_label_match" if valid_until_hit else "valid_until_label_missing"
            ),
            confidence=0.7 if valid_until_hit else 0.0,
            detail=valid_until_hit,
        )

    ref_no_hit = _label_in_text(text, _REF_NO_LABELS)
    decision.add_node(
        name="reference_no_detected",
        value=bool(ref_no_hit),
        reason_code="reference_no_label_match" if ref_no_hit else "reference_no_label_missing",
        confidence=0.5 if ref_no_hit else 0.0,
        detail=ref_no_hit,
    )

    replacement = False
    if cert_type and ctx.existing_documents_index:
        for entry in ctx.existing_documents_index:
            if str(entry.get("doc_type") or "") == cert_type:
                replacement = True
                break
    decision.add_node(
        name="is_replacement_of_existing",
        value=replacement,
        reason_code="replacement_match" if replacement else "no_existing_doc_for_type",
        confidence=0.8 if replacement else 0.0,
    )

    if not cert_type:
        decision.required_missing.append("cert_type")
    if not skip_expiry and not (valid_from_hit or valid_until_hit or date_pattern_hit):
        decision.required_missing.append("valid_from_or_until")

    return decision


# --- CEIDG-Dateiname → Subunternehmer-Override ---
# Wird von email_stage._extract_attachment_features aufgerufen (dort ist db verfügbar).

_CEIDG_SUFFIX_STRIP = re.compile(
    r'[-_\s]+(cidg|ceidg|aktywny|aktuell|poprzednia|alte|gewerbe|pl|krs|firma|'
    r'anmeldung|eintrag|ewidencji|register|registrierung).*$',
    re.IGNORECASE,
)
_NAME_SPLIT = re.compile(r'[-_\s]+')


def extract_contractor_from_ceidg_filename(
    db: object,
    attachment_filename: str,
) -> dict | None:
    """Extrahiert den Personennamen aus einem CEIDG-Dateinamen und sucht
    den passenden Subunternehmer in der DB.
    Gibt {'override_entity_kind', 'override_prematch_entity_id',
          'override_prematch_label'} zurück oder None.

    Beispiel: "Mariusz_Pietrusiak-_CIDG_aktywny_PL.pdf" → Mariusz Pietrusiak
    """
    from app.models.contractor import Contractor
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    if not isinstance(db, Session):
        return None
    stem = re.sub(r'\.[^.]+$', '', str(attachment_filename or "")).strip()
    clean = _CEIDG_SUFFIX_STRIP.sub('', stem)
    tokens = [t.strip().lower() for t in _NAME_SPLIT.split(clean) if len(t.strip()) >= 2]
    if len(tokens) < 2:
        return None

    contractors = db.execute(
        select(
            Contractor.id,
            Contractor.contractor_name,
            Contractor.contractor_first_name,
        ).where(Contractor.deleted_at.is_(None))
    ).all()

    for c_id, last_name, first_name in contractors:
        last_n = str(last_name or "").strip().lower()
        first_n = str(first_name or "").strip().lower()
        if not last_n:
            continue
        if last_n in tokens and (not first_n or first_n in tokens):
            return {
                "override_entity_kind": "subunternehmer",
                "override_prematch_entity_id": str(c_id),
                "override_prematch_label": (
                    f"{first_name} {last_name}".strip() if first_name else last_name
                ),
            }
    return None


def validate_decision(decision: Decision, *, doc_type_code: str | None = None) -> tuple[Decision, list[str]]:
    from app.services.matchers.heuristic_engine import FieldEngine

    return FieldEngine.validate_decision(decision, doc_type_code=str(doc_type_code or decision.doc_type_code or ""))


__all__ = ["CERT_TYPES_NO_EXPIRY", "evaluate", "infer_subscheine_doc_type", "validate_decision"]
