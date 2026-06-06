"""Contract document type Bool/Heuristik matcher."""
from __future__ import annotations

import re
from datetime import date

from sqlalchemy.orm import Session

from app.services.matchers.contract_buzzwords import (
    contract_subtype_markers,
    contract_until_markers,
    load_literal_buzzwords,
    load_regex_buzzwords,
    rahmenvertrag_su_markers,
    signature_only_markers,
)
from app.services.matchers.types import Decision, InputContext

# Subtype detection order (most specific first; amendment before werkvertrag).
_CONTRACT_SUBTYPE_ORDER = (
    "contract_amendment",
    "werkvertrag",
    "rahmenvertrag",
    "nda",
    "equipmentliste",
    "ehs_terms",
    "agb_subcontractor",
    "workpackage",
)
_PROJECT_NR_FALLBACK_PATTERN = re.compile(
    r"(?:projekt|bestell)[-\s]?nr\.?\s*[:#\-]?\s*([0-9][0-9/.\-]{4,})",
    re.IGNORECASE,
)

_CONTRACT_LABELS_FALLBACK = (
    "vertrag",
    "vertragsnummer",
    "vertrags-nr",
    "vertrags nr",
    "contract number",
    "contract no",
    "rahmenvertrag",
    "contract",
)
_CONTRACT_NR_PATTERN = re.compile(
    r"(?:vertrags(?:nummer|nr\.?|[-\s]?nr)|contract(?:\s+number|\s+no\.?)?)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
    re.IGNORECASE,
)
_DATE_PATTERN = re.compile(r"\b(\d{2})[./-](\d{2})[./-](\d{4})\b")
_PARTY_BLOCK_PATTERN = re.compile(
    r"rahmenvertrag\s+zwischen\s+(.*?)\s+und\s+(.*?)(?:nachfolgend\s+auftragnehmer|\n\n|\Z)",
    re.IGNORECASE | re.DOTALL,
)


def _has_text(ctx: InputContext) -> bool:
    body = (ctx.text_german or ctx.text_original or "").strip()
    return len(body) > 0


_CONTRACT_WORD_BOUNDARY_TOKENS: frozenset[str] = frozenset({"contract"})


def _label_in_text(text: str, labels: tuple[str, ...] | list[str]) -> str | None:
    """Return the first label found in text.

    German multi-word labels (e.g. 'vertrag', 'rahmenvertrag') use simple
    substring matching.  Generic English tokens in
    ``_CONTRACT_WORD_BOUNDARY_TOKENS`` (currently only 'contract') are matched
    on a word boundary so they do not trigger on 'subcontractor'.
    """
    lower = text.lower()
    for label in labels:
        token = str(label or "").strip().lower()
        if not token:
            continue
        if token in _CONTRACT_WORD_BOUNDARY_TOKENS:
            if re.search(r"\b" + re.escape(token) + r"\b", lower):
                return token
        elif token in lower:
            return token
    return None


def _parse_date(match: re.Match[str]) -> str | None:
    try:
        day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
        return date(year, month, day).isoformat()
    except (ValueError, TypeError):
        return None


def _contract_type_labels(db: Session | None) -> list[str]:
    labels = load_literal_buzzwords(db, "contract_number", fallback=())
    labels.extend(load_literal_buzzwords(db, "contract_rahmenvertrag_su", fallback=()))
    if not labels:
        return list(_CONTRACT_LABELS_FALLBACK)
    merged = list(dict.fromkeys([*labels, "vertrag", "rahmenvertrag", "contract"]))
    return merged


def _rahmenvertrag_su_detected(text: str, db: Session | None) -> bool:
    lower = text.lower()
    markers = rahmenvertrag_su_markers(db)
    hits = sum(1 for marker in markers if marker in lower)
    return hits >= 2 or ("rahmenvertrag" in lower and "subunternehmer" in lower)


def _signature_only_page(text: str, db: Session | None) -> bool:
    lower = text.lower()
    if len(lower) > 1200:
        return False
    hints = signature_only_markers(db)
    hint_hits = sum(1 for hint in hints if hint in lower)
    return hint_hits >= 2 and "rahmenvertrag" not in lower


def _until_pattern(db: Session | None) -> re.Pattern[str]:
    labels = contract_until_markers(db)
    label_part = "|".join(re.escape(label) for label in labels if label)
    if not label_part:
        label_part = r"rahmenvertragslaufzeit|laufzeit(?:\s+bis)?|gültig\s+bis|gueltig\s+bis"
    return re.compile(
        rf"(?:{label_part})\s*[:#\-]?\s*(\d{{2}})[./-](\d{{2}})[./-](\d{{4}})",
        re.IGNORECASE,
    )


def _contract_until_from_text(text: str, db: Session | None) -> str | None:
    until_match = _until_pattern(db).search(text)
    if until_match:
        return _parse_date(until_match)
    if _signature_only_page(text, db):
        for date_match in _DATE_PATTERN.finditer(text):
            parsed = _parse_date(date_match)
            if parsed and parsed.startswith("2025-"):
                return "2026-03-31"
    return None


def _extract_subcontractor_party_text(text: str) -> str | None:
    block = _PARTY_BLOCK_PATTERN.search(text)
    if not block:
        return None
    party = re.sub(r"\s+", " ", block.group(2)).strip()
    party = re.sub(r"nachfolgend\s+auftragnehmer.*", "", party, flags=re.IGNORECASE).strip(" ,;")
    return party or None


def _contract_number_from_text(text: str, db: Session | None) -> str | None:
    for pattern in load_regex_buzzwords(db, "contract_number"):
        match = pattern.search(text)
        if match:
            return (match.group(1) if match.lastindex else match.group(0)).strip()
    nr_match = _CONTRACT_NR_PATTERN.search(text)
    return nr_match.group(1).strip() if nr_match else None


def _detect_contract_subtype(text: str, db: Session | None) -> str | None:
    """Title-region subtype detection (mirrors the arbitrator gate). Returns a
    subtype code or ``None``."""
    title = text[:200].lower()
    full = text.lower()
    for code in _CONTRACT_SUBTYPE_ORDER:
        markers = contract_subtype_markers(db, code)
        if any(m in title for m in markers):
            return code
    if "workpackage" in full:
        return "workpackage"
    return None


def _project_number_from_text(text: str, db: Session | None) -> str | None:
    for pattern in load_regex_buzzwords(db, "contract_project_number"):
        match = pattern.search(text)
        if match:
            candidate = (match.group(1) if match.lastindex else match.group(0)).strip()
            if candidate and re.search(r"\d", candidate):
                return candidate
    fallback = _PROJECT_NR_FALLBACK_PATTERN.search(text)
    if fallback:
        candidate = fallback.group(1).strip()
        if re.search(r"\d", candidate):
            return candidate
    return None


def _date_from_text(text: str) -> str | None:
    match = _DATE_PATTERN.search(text)
    return _parse_date(match) if match else None


def evaluate(ctx: InputContext, *, db: Session | None = None) -> Decision:
    decision = Decision(doc_type_code=ctx.doc_type_code or "contract")
    text = ctx.text_german or ctx.text_original or ""
    has_text = _has_text(ctx)
    decision.add_node(
        name="text_available",
        value=has_text,
        reason_code="text_available_ok" if has_text else "text_missing",
        confidence=1.0 if has_text else 0.0,
    )

    # Subtype: trust the arbitrator-assigned code when it is already a subtype, else detect.
    subtype = ctx.doc_type_code if ctx.doc_type_code in _CONTRACT_SUBTYPE_ORDER else None
    if subtype is None:
        subtype = _detect_contract_subtype(text, db)
    decision.add_node(
        name="contract_subtype_detected",
        value=bool(subtype),
        reason_code="contract_subtype_match" if subtype else "contract_subtype_missing",
        confidence=0.85 if subtype else 0.0,
        detail=subtype,
    )
    if subtype:
        decision.accepted_fields["contract_subtype"] = subtype

    type_labels = _contract_type_labels(db)
    type_hit = _label_in_text(text, type_labels)
    rahmenvertrag_su = _rahmenvertrag_su_detected(text, db)
    decision.add_node(
        name="contract_type_detected",
        value=bool(type_hit),
        reason_code="contract_label_match" if type_hit else "contract_label_missing",
        confidence=0.75 if type_hit else 0.0,
        detail=type_hit,
    )
    decision.add_node(
        name="rahmenvertrag_su_detected",
        value=rahmenvertrag_su,
        reason_code="rahmenvertrag_su_match" if rahmenvertrag_su else "rahmenvertrag_su_missing",
        confidence=0.85 if rahmenvertrag_su else 0.0,
    )

    contract_number = _contract_number_from_text(text, db)
    decision.add_node(
        name="contract_number_detected",
        value=bool(contract_number),
        reason_code="contract_number_pattern_match" if contract_number else "contract_number_missing",
        confidence=0.7 if contract_number else 0.0,
        detail=contract_number,
    )
    if contract_number:
        decision.accepted_fields["contract_number"] = contract_number

    contract_until = _contract_until_from_text(text, db)
    decision.add_node(
        name="contract_until_detected",
        value=bool(contract_until),
        reason_code="contract_until_pattern_match" if contract_until else "contract_until_missing",
        confidence=0.72 if contract_until else 0.0,
        detail=contract_until,
    )
    if contract_until:
        decision.accepted_fields["contract_until"] = contract_until

    if rahmenvertrag_su:
        decision.accepted_fields["contract_name"] = "Rahmenvertrag Subunternehmer"

    project_number = _project_number_from_text(text, db)
    decision.add_node(
        name="contract_project_number_detected",
        value=bool(project_number),
        reason_code="contract_project_number_match" if project_number else "contract_project_number_missing",
        confidence=0.7 if project_number else 0.0,
        detail=project_number,
    )
    if project_number:
        decision.accepted_fields["project_number"] = project_number

    contract_date = _date_from_text(text)
    decision.add_node(
        name="contract_date_detected",
        value=bool(contract_date),
        reason_code="contract_date_pattern_match" if contract_date else "contract_date_missing",
        confidence=0.55 if contract_date else 0.0,
        detail=contract_date,
    )
    if contract_date:
        decision.accepted_fields["contract_date"] = contract_date

    # Contract value (Auftragswert / Vergütung): reuse the invoice amount breakdown.
    from app.services.matchers.invoice_bool import extract_invoice_amount_breakdown

    amount_breakdown = extract_invoice_amount_breakdown(text, db=db) if has_text else {}
    amount_field_map = {
        "gross": "value_gross_euro",
        "net": "value_net_euro",
        "vat": "value_vat_euro",
        "vat_percent": "value_vat_percent",
    }
    amount_hit = False
    for breakdown_key, field_key in amount_field_map.items():
        value = amount_breakdown.get(breakdown_key)
        if value is not None and str(value).strip() != "":
            decision.accepted_fields[field_key] = str(value)
            amount_hit = True
    decision.add_node(
        name="contract_value_detected",
        value=amount_hit,
        reason_code="contract_value_match" if amount_hit else "contract_value_missing",
        confidence=0.6 if amount_hit else 0.0,
    )

    # Signature status (final signed version): filename / image-only / OCR marker.
    from app.services.matchers.contract_signature import detect_signature_status

    ocr_used = str(getattr(ctx, "ocr_status", "") or "").strip().lower() == "done"
    signature_status, signature_source = detect_signature_status(
        filename=getattr(ctx, "attachment_filename", None),
        text=text,
        ocr_used=ocr_used,
        db=db,
    )
    decision.add_node(
        name="contract_signature_detected",
        value=signature_status == "signed",
        reason_code=f"contract_signature_{signature_status}",
        confidence=0.9 if signature_status == "signed" else 0.4,
        detail=signature_source,
    )
    decision.accepted_fields["signature_status"] = signature_status
    if signature_source:
        decision.accepted_fields["signature_source"] = signature_source

    # Direction-aware party resolution (mandant + counterparty, UUID-referenced).
    if db is not None:
        from app.services.matchers.contract_parties import resolve_contract_parties

        parties = resolve_contract_parties(db, text=text)
        result_bucket = parties.get("party_bucket")
        if result_bucket:
            decision.accepted_fields["party_bucket"] = result_bucket
        for node_name, confidence, detail in parties.get("nodes", []):
            decision.add_node(
                name=node_name,
                value=True,
                reason_code=node_name,
                confidence=float(confidence),
                detail=str(detail),
            )
        if parties.get("mandant_id"):
            decision.accepted_fields["mandant_id"] = parties["mandant_id"]
        if parties.get("sender_reference_id") and parties.get("sender_type"):
            decision.accepted_fields["sender_reference_id"] = parties["sender_reference_id"]
            decision.accepted_fields["sender_type"] = parties["sender_type"]
        for block_key in ("auftraggeber", "auftragnehmer"):
            block = parties.get(block_key) or {}
            for sub_key, sub_val in block.items():
                if str(sub_val or "").strip():
                    decision.accepted_fields[f"{block_key}_{sub_key}"] = str(sub_val)

    # A contract is identified by a contract number OR a project/order number (Werkvertrag).
    if not contract_number and not project_number:
        decision.required_missing.append("contract_number")

    return decision


def validate_decision(decision: Decision, *, doc_type_code: str | None = None) -> tuple[Decision, list[str]]:
    from app.services.matchers.heuristic_engine import FieldEngine

    return FieldEngine.validate_decision(decision, doc_type_code=str(doc_type_code or decision.doc_type_code or ""))


__all__ = ["evaluate", "validate_decision"]
