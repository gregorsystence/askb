"""Deterministic invoice policy engine and learning helpers."""
from __future__ import annotations

import hashlib
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.models.invoice_learning_memory import InvoiceLearningMemory
from app.schemas.invoice_policy import FinalizeContract, InvoiceInputContext, InvoiceProposalSet

POLICY_VERSION = "invoice-policy-v1"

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
    if row is None:
        return {}
    return dict(row.accepted_fields or {})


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
            accepted_fields=dict(accepted_fields or {}),
            corrected_fields=dict(corrected_fields or {}),
            rejected_fields={},
        )
        db.add(row)
        return
    row.sender_email = email
    row.source_kind = source_kind
    row.confidence_score = int(row.confidence_score or 0) + 1
    if accepted_fields:
        row.accepted_fields = dict(accepted_fields)
    if corrected_fields:
        row.corrected_fields = dict(corrected_fields)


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

    ordered_sources = [
        ("deterministic", proposals.deterministic),
        ("learned", proposals.learned),
        ("typed_llm", proposals.typed_llm),
        ("llm", proposals.llm),
    ]
    for source_name, fields in ordered_sources:
        for field, value in (fields or {}).items():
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
        total = gross
    if gross is None and total is not None:
        final_fields["value_gross_euro"] = str(total)

    if _reverse_charge_hint(context.text_german or context.text_original):
        final_fields["tax_exchange"] = True
        final_fields["value_vat_euro"] = "0.00"
        final_fields["value_vat_percent"] = "0.00"
        if _as_decimal(final_fields.get("value_net_euro")) is None and _as_decimal(final_fields.get("value_euro")) is not None:
            final_fields["value_net_euro"] = final_fields.get("value_euro")
        validation_flags.append("rule_reverse_charge_forced")

    vat = _as_decimal(final_fields.get("value_vat_euro"))
    total = _as_decimal(final_fields.get("value_euro"))
    if vat is not None and total is not None and vat == total:
        final_fields["value_vat_euro"] = "0.00"
        final_fields["value_vat_percent"] = "0.00"
        final_fields["tax_exchange"] = True
        validation_flags.append("vat_equals_total_corrected")

    for required in ("invoice_nr", "value_euro", "recipient_company", "sender_company"):
        if str(final_fields.get(required) or "").strip() == "":
            required_missing.append(required)
    if required_missing:
        blocking_reasons.append("required_fields_missing")

    return FinalizeContract(
        policy_version=POLICY_VERSION,
        final_fields=final_fields,
        accepted_fields=accepted_fields,
        rejected_fields=rejected_fields,
        rejection_reasons=rejection_reasons,
        blocking_reasons=blocking_reasons,
        validation_flags=sorted(set(validation_flags)),
        required_missing=sorted(set(required_missing)),
    )

