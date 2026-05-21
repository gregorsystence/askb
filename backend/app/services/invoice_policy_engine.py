"""Deterministic invoice policy engine and learning helpers."""
from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.models.invoice_learning_memory import InvoiceLearningMemory
from app.schemas.invoice_policy import FinalizeContract, InvoiceInputContext, InvoiceProposalSet

POLICY_VERSION = "invoice-policy-v1"
POLICY_FIELD_STATUS_VALUES = {"provided", "derived", "allowed_empty", "missing_invalid"}
POLICY_TRACKED_FIELDS = [
    "sender_name",
    "sender_firstname",
    "sender_company",
    "sender_street",
    "sender_hausnr",
    "sender_plz",
    "sender_city",
    "sender_country",
    "sender_email",
    "recipient_name",
    "recipient_firstname",
    "recipient_company",
    "recipient_street",
    "recipient_hausnr",
    "recipient_city",
    "recipient_plz",
    "recipient_country",
    "invoice_nr",
    "invoice_date",
    "value_euro",
    "value_net_euro",
    "value_vat_euro",
    "value_gross_euro",
    "tax_exchange",
]

_COMPANY_NOISE_TOKENS = (
    "zahlungsart",
    "iban",
    "bic",
    "swift",
    "santander",
    "bank",
    "§13b",
    "reverse charge",
    "steuerschuld",
)


def _normalize_text(value: str | None) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text


def _fingerprint(value: str | None) -> str:
    return hashlib.sha256(_normalize_text(value).encode("utf-8")).hexdigest()


def _sanitize_json_fields(value: dict[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, raw in dict(value or {}).items():
        if isinstance(raw, Decimal):
            out[str(key)] = str(raw)
        elif isinstance(raw, (dict, list, tuple)):
            out[str(key)] = json.loads(json.dumps(raw, default=str))
        else:
            out[str(key)] = raw
    return out


def _as_decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    cleaned = str(value).replace("€", "").replace(" ", "").replace(",", ".")
    cleaned = re.sub(r"[^0-9.\-]", "", cleaned)
    if not cleaned:
        return None
    try:
        return Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None


def _looks_like_noise_company(value: str | None) -> bool:
    text = _normalize_text(value)
    if not text:
        return False
    return any(token in text for token in _COMPANY_NOISE_TOKENS)


def _reverse_charge_hint(text: str | None) -> bool:
    low = _normalize_text(text)
    return ("§13b" in low) or ("reverse charge" in low) or ("steuerschuldnerschaft" in low)


def _split_person_name(value: str | None) -> tuple[str | None, str | None]:
    text = str(value or "").strip()
    if not text:
        return None, None
    parts = [p for p in re.split(r"\s+", text) if p]
    if len(parts) <= 1:
        return parts[0], None
    return parts[-1], " ".join(parts[:-1])


def load_learning_proposal(
    db: Session,
    *,
    sender_type: str | None,
    sender_reference_id: str | None,
    sender_email: str | None,
    text_original: str | None,
) -> dict[str, Any]:
    text_fp = _fingerprint(text_original)
    structure_fp = _fingerprint((text_original or "")[:1200])
    stmt = (
        select(InvoiceLearningMemory)
        .where(
            InvoiceLearningMemory.deleted_at.is_(None),
            InvoiceLearningMemory.text_fingerprint == text_fp,
        )
        .order_by(InvoiceLearningMemory.confidence_score.desc(), InvoiceLearningMemory.updated_at.desc())
        .limit(1)
    )
    sender_ref = str(sender_reference_id or "").strip()
    sender_kind = str(sender_type or "").strip()
    if sender_ref and sender_kind:
        stmt = stmt.where(
            and_(
                InvoiceLearningMemory.sender_reference_id == sender_ref,
                InvoiceLearningMemory.sender_type == sender_kind,
            )
        )
    elif sender_email:
        stmt = stmt.where(InvoiceLearningMemory.sender_email == str(sender_email).strip().lower())
    row = db.execute(stmt).scalar_one_or_none()
    if row is not None:
        proposal = dict(row.accepted_fields or {})
        proposal["_learning_memory_id"] = str(row.id)
        proposal["_learning_source_kind"] = str(row.source_kind or "auto_finalized")
        proposal["_learning_match_mode"] = "text_fingerprint_exact"
        return proposal

    # Drift-aware fallback: same sender + structure fingerprint, but changed text fingerprint.
    drift_stmt = (
        select(InvoiceLearningMemory)
        .where(
            InvoiceLearningMemory.deleted_at.is_(None),
            InvoiceLearningMemory.structure_fingerprint == structure_fp,
        )
        .order_by(InvoiceLearningMemory.confidence_score.desc(), InvoiceLearningMemory.updated_at.desc())
        .limit(1)
    )
    if sender_ref and sender_kind:
        drift_stmt = drift_stmt.where(
            and_(
                InvoiceLearningMemory.sender_reference_id == sender_ref,
                InvoiceLearningMemory.sender_type == sender_kind,
            )
        )
    elif sender_email:
        drift_stmt = drift_stmt.where(InvoiceLearningMemory.sender_email == str(sender_email).strip().lower())
    drift_row = db.execute(drift_stmt).scalar_one_or_none()
    if drift_row is None:
        return {}
    proposal = dict(drift_row.accepted_fields or {})
    proposal["_learning_memory_id"] = str(drift_row.id)
    proposal["_learning_source_kind"] = str(drift_row.source_kind or "auto_finalized")
    proposal["_learning_match_mode"] = "structure_fingerprint_drift"
    proposal["_learning_drift_detected"] = True
    return proposal


def remember_policy_feedback(
    db: Session,
    *,
    sender_type: str | None,
    sender_reference_id: str | None,
    sender_email: str | None,
    text_original: str | None,
    accepted_fields: dict[str, Any],
    corrected_fields: dict[str, Any] | None = None,
    source_kind: str = "auto",
) -> None:
    text_fp = _fingerprint(text_original)
    sender_ref = str(sender_reference_id or "").strip() or None
    sender_kind = str(sender_type or "").strip() or None
    email = str(sender_email or "").strip().lower() or None
    row = db.execute(
        select(InvoiceLearningMemory).where(
            InvoiceLearningMemory.deleted_at.is_(None),
            InvoiceLearningMemory.sender_type == sender_kind,
            InvoiceLearningMemory.sender_reference_id == sender_ref,
            InvoiceLearningMemory.text_fingerprint == text_fp,
        )
    ).scalar_one_or_none()
    if row is None:
        row = InvoiceLearningMemory(
            sender_type=sender_kind,
            sender_reference_id=sender_ref,
            sender_email=email,
            text_fingerprint=text_fp,
            structure_fingerprint=_fingerprint((text_original or "")[:1200]),
            source_kind=source_kind,
            confidence_score=1,
            accepted_fields=_sanitize_json_fields(accepted_fields),
            corrected_fields=_sanitize_json_fields(corrected_fields),
            rejected_fields={},
        )
        db.add(row)
        return
    row.sender_email = email
    row.source_kind = source_kind
    row.confidence_score = int(row.confidence_score or 0) + (2 if source_kind == "manual_corrected" else 1)
    row.structure_fingerprint = _fingerprint((text_original or "")[:1200])
    if accepted_fields:
        row.accepted_fields = _sanitize_json_fields(accepted_fields)
    if corrected_fields:
        row.corrected_fields = _sanitize_json_fields(corrected_fields)


PARTY_FIELD_NAMES = {
    "sender_name",
    "sender_firstname",
    "sender_company",
    "sender_street",
    "sender_hausnr",
    "sender_plz",
    "sender_city",
    "sender_country",
    "sender_email",
    "recipient_name",
    "recipient_firstname",
    "recipient_company",
    "recipient_street",
    "recipient_hausnr",
    "recipient_plz",
    "recipient_city",
    "recipient_country",
}


def evaluate_policy(
    *,
    context: InvoiceInputContext,
    proposals: InvoiceProposalSet,
) -> FinalizeContract:
    final_fields: dict[str, Any] = {}
    accepted_fields: dict[str, Any] = {}
    rejected_fields: dict[str, Any] = {}
    rejection_reasons: dict[str, list[str]] = {}
    blocking_reasons: list[str] = []
    validation_flags: list[str] = []
    required_missing: list[str] = []
    derived_fields: set[str] = set()
    field_status: dict[str, str] = {}

    db_party_fields: set[str] = set()
    for db_source in (proposals.db_master or {}, proposals.db_history or {}):
        for field, value in db_source.items():
            if field in PARTY_FIELD_NAMES and str(value or "").strip() not in {"", "None"}:
                db_party_fields.add(field)

    ordered_sources = [
        ("db_master", proposals.db_master),
        ("db_history", proposals.db_history),
        ("deterministic", proposals.deterministic),
        ("learned", proposals.learned),
        ("typed_llm", proposals.typed_llm),
        ("llm", proposals.llm),
    ]
    for source_name, fields in ordered_sources:
        for field, value in (fields or {}).items():
            if str(field or "").startswith("_"):
                continue
            if field in PARTY_FIELD_NAMES and field in db_party_fields and source_name not in {"db_master", "db_history"}:
                continue
            if field in final_fields and final_fields[field] not in (None, ""):
                continue
            final_fields[field] = value
            accepted_fields[field] = value

    for text_field in ("sender_company", "recipient_company", "recipient_name"):
        value = str(final_fields.get(text_field) or "").strip()
        if value and _looks_like_noise_company(value):
            rejected_fields[text_field] = value
            accepted_fields.pop(text_field, None)
            final_fields[text_field] = None
            rejection_reasons[text_field] = ["reject_payment_or_tax_noise"]
            validation_flags.append(f"{text_field}_implausible")

    rec_name = str(final_fields.get("recipient_name") or "").strip()
    if rec_name:
        last, first = _split_person_name(rec_name)
        final_fields["recipient_name"] = last
        if first and not str(final_fields.get("recipient_firstname") or "").strip():
            final_fields["recipient_firstname"] = first

    total = _as_decimal(final_fields.get("value_euro"))
    gross = _as_decimal(final_fields.get("value_gross_euro"))
    vat = _as_decimal(final_fields.get("value_vat_euro"))
    if total is None and gross is not None:
        final_fields["value_euro"] = str(gross)
        derived_fields.add("value_euro")
        total = gross
    if gross is None and total is not None:
        final_fields["value_gross_euro"] = str(total)
        derived_fields.add("value_gross_euro")

    if _reverse_charge_hint(context.text_german or context.text_original):
        final_fields["tax_exchange"] = True
        final_fields["value_vat_euro"] = "0.00"
        final_fields["value_vat_percent"] = "0.00"
        derived_fields.update({"tax_exchange", "value_vat_euro"})
        if _as_decimal(final_fields.get("value_net_euro")) is None and _as_decimal(final_fields.get("value_euro")) is not None:
            final_fields["value_net_euro"] = final_fields.get("value_euro")
            derived_fields.add("value_net_euro")
        validation_flags.append("rule_reverse_charge_forced")

    vat = _as_decimal(final_fields.get("value_vat_euro"))
    total = _as_decimal(final_fields.get("value_euro"))
    if vat is not None and total is not None and vat == total:
        final_fields["value_vat_euro"] = "0.00"
        final_fields["value_vat_percent"] = "0.00"
        final_fields["tax_exchange"] = True
        derived_fields.update({"tax_exchange", "value_vat_euro"})
        validation_flags.append("vat_equals_total_corrected")

    if str(final_fields.get("invoice_nr") or "").strip() == "":
        required_missing.append("invoice_nr")
    if str(final_fields.get("invoice_date") or "").strip() == "":
        required_missing.append("invoice_date")
    if _as_decimal(final_fields.get("value_euro")) is None:
        required_missing.append("value_euro")
    if str(final_fields.get("recipient_company") or "").strip() == "" and str(final_fields.get("recipient_name") or "").strip() == "":
        required_missing.append("recipient_company_or_recipient_name")
    if str(final_fields.get("sender_company") or "").strip() == "" and str(final_fields.get("sender_name") or "").strip() == "":
        required_missing.append("sender_company_or_sender_name")

    for field in POLICY_TRACKED_FIELDS:
        raw = final_fields.get(field)
        has_value = False
        if field in {"tax_exchange"}:
            has_value = raw is not None
        elif field.startswith("value_"):
            has_value = _as_decimal(raw) is not None
        else:
            has_value = str(raw or "").strip() != ""
        if has_value:
            field_status[field] = "derived" if field in derived_fields else "provided"
            continue
        if field in {"sender_firstname", "recipient_firstname"}:
            field_status[field] = "allowed_empty"
            continue
        if field == "sender_company" and str(final_fields.get("sender_name") or "").strip():
            field_status[field] = "allowed_empty"
            continue
        if field == "recipient_company" and str(final_fields.get("recipient_name") or "").strip():
            field_status[field] = "allowed_empty"
            continue
        if field == "recipient_name" and str(final_fields.get("recipient_company") or "").strip():
            field_status[field] = "allowed_empty"
            continue
        if field == "value_vat_euro" and bool(final_fields.get("tax_exchange")):
            final_fields["value_vat_euro"] = "0.00"
            field_status[field] = "derived"
            derived_fields.add(field)
            continue
        if field == "value_net_euro" and _as_decimal(final_fields.get("value_euro")) is not None and bool(final_fields.get("tax_exchange")):
            final_fields["value_net_euro"] = final_fields.get("value_euro")
            field_status[field] = "derived"
            derived_fields.add(field)
            continue
        field_status[field] = "missing_invalid"

    if required_missing:
        blocking_reasons.append("required_fields_missing")
    logical_complete_count = sum(1 for status in field_status.values() if status in {"provided", "derived", "allowed_empty"})
    logical_complete_total = len(POLICY_TRACKED_FIELDS)
    finalize_contract_complete = logical_complete_count >= logical_complete_total and not required_missing

    for field, status in field_status.items():
        if status not in POLICY_FIELD_STATUS_VALUES:
            field_status[field] = "missing_invalid"

    return FinalizeContract(
        policy_version=POLICY_VERSION,
        final_fields=final_fields,
        accepted_fields=accepted_fields,
        rejected_fields=rejected_fields,
        rejection_reasons=rejection_reasons,
        blocking_reasons=blocking_reasons,
        validation_flags=sorted(set(validation_flags)),
        required_missing=sorted(set(required_missing)),
        field_status=field_status,
        logical_complete_count=int(logical_complete_count),
        logical_complete_total=int(logical_complete_total),
        finalize_contract_complete=bool(finalize_contract_complete),
    )

