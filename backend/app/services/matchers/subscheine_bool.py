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

from app.services.matchers.types import Decision, InputContext


_CERT_TYPE_LABELS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("a1_certificate", ("a1-bescheinigung", "a1 bescheinigung", "formularz a1", "a1-formular", "certificate a1", "zaświadczenie a1")),
    ("stapler_certificate", ("staplerschein", "flurförderfahrzeug", "gabelstapler", "fork lift", "wózek widłowy")),
    ("lift_certificate", ("hebebühne", "arbeitsbühne", "podest ruchomy", "aerial work platform", "scissor lift", "podnośnik")),
    ("welder_certificate", ("schweisserpass", "schweißerpass", "świadectwo spawacza", "welding certificate")),
    ("insurance_certificate", ("versicherung", "versicherungsbestätigung", "haftpflicht", "ubezpieczenie", "insurance certificate")),
    ("tax_certificate", ("steuerbescheinigung", "freistellungsbescheinigung", "zaświadczenie podatkowe", "tax certificate")),
    ("first_aid_certificate", ("ersthelfer", "first aid", "pierwsza pomoc", "pierwszej pomocy")),
)

_VALID_FROM_LABELS = (
    "gültig ab",
    "gültig von",
    "gültig vom",
    "valid from",
    "ważne od",
    "ausgestellt am",
    "issue date",
    "data wystawienia",
)
_VALID_UNTIL_LABELS = (
    "gültig bis",
    "ablauf",
    "ablaufdatum",
    "valid until",
    "ważne do",
    "expiry date",
    "data ważności",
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


def _detect_cert_type(text: str) -> tuple[str | None, str | None]:
    lower = text.lower()
    for code, labels in _CERT_TYPE_LABELS:
        for label in labels:
            if label in lower:
                return code, label
    return None, None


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

    cert_type, hit_label = _detect_cert_type(text)
    decision.add_node(
        name="cert_type_detected",
        value=bool(cert_type),
        reason_code=f"cert_type_label_match:{cert_type}" if cert_type else "cert_type_label_missing",
        confidence=0.9 if cert_type else 0.0,
        detail=hit_label,
    )
    if cert_type:
        decision.accepted_fields["cert_type"] = cert_type

    issue_date = _extract_labeled_date(text, _VALID_FROM_LABELS)
    expiry_date = _extract_labeled_date(text, _VALID_UNTIL_LABELS)
    reference_no = _extract_reference_no(text)
    if issue_date:
        decision.accepted_fields["issue_date"] = issue_date
        decision.accepted_fields["valid_from"] = issue_date
    if expiry_date:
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
    if not (valid_from_hit or valid_until_hit or date_pattern_hit):
        decision.required_missing.append("valid_from_or_until")

    return decision


__all__ = ["evaluate"]
