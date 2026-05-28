"""Adapter: PaymentsStageItem ORM -> Payment classification DTO bundle."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.finanzen import PaymentsStageItem
from app.schemas.finanzen.payment_classification_dtos import (
    PaymentAbgleichDTO,
    PaymentCandidateDTO,
    PaymentClassificationBundleDTO,
    PaymentEntscheidungDTO,
    PaymentZielDTO,
)
from app.services.payment_stage_matching_contract import (
    build_payment_matching_preview,
    compose_matching_reasons_for_api,
    read_abgleich,
    read_entscheidung,
)


def _entity_label(db: Session, entity_kind: str | None, entity_id) -> str | None:
    if not entity_kind or not entity_id:
        return None
    from uuid import UUID

    from app.models.contractor import Contractor
    from app.models.customer import Customer
    from app.models.mandant import Mandant
    from app.models.supplier import Supplier

    try:
        eid = UUID(str(entity_id))
    except (ValueError, TypeError):
        return None
    if entity_kind == "kunde":
        row = db.get(Customer, eid)
        return row.company_name if row else None
    if entity_kind == "lieferant":
        row = db.get(Supplier, eid)
        return (row.company or row.name) if row else None
    if entity_kind == "subunternehmer":
        row = db.get(Contractor, eid)
        return (row.contractor_company or row.contractor_name) if row else None
    if entity_kind == "mandant":
        row = db.get(Mandant, eid)
        return row.company_name if row else None
    return None


def _candidates(raw: list | None) -> list[PaymentCandidateDTO]:
    out: list[PaymentCandidateDTO] = []
    for row in raw or []:
        if not isinstance(row, dict):
            continue
        try:
            out.append(PaymentCandidateDTO.model_validate(row))
        except Exception:
            continue
    return out


def build_payment_ziel_dto(db: Session, item: PaymentsStageItem) -> PaymentZielDTO:
    label = _entity_label(db, item.entity_kind, item.entity_id)
    return PaymentZielDTO(
        stage_item_id=str(item.id),
        booking_date=item.booking_date.isoformat() if item.booking_date else None,
        value_date=item.value_date.isoformat() if item.value_date else None,
        amount=item.amount,
        currency=item.currency or "EUR",
        direction=item.direction,
        counterparty_name=item.counterparty_name,
        counterparty_iban=item.counterparty_iban,
        purpose=item.purpose,
        entity_kind=item.entity_kind,
        entity_id=str(item.entity_id) if item.entity_id else None,
        entity_label=label,
        bank_account_id=str(item.bank_account_id) if item.bank_account_id else None,
        invoice_id=str(item.invoice_id) if item.invoice_id else None,
        invoice_nr_extracted=item.invoice_nr_extracted,
        bb_posting_account=getattr(item, "bb_posting_account", None),
        bb_external_id=item.bb_external_id,
        commit_eligible=bool(item.commit_eligible),
        blocking_reasons=list(item.blocking_reasons or []),
    )


def build_payment_classification_bundle(db: Session, item: PaymentsStageItem) -> PaymentClassificationBundleDTO:
    abgleich_raw = read_abgleich(item)
    entscheidung_raw = read_entscheidung(item)
    entity_label = _entity_label(db, item.entity_kind, item.entity_id) or entscheidung_raw.get("entity_label")

    abgleich = PaymentAbgleichDTO(
        version=int(abgleich_raw.get("version") or 1),
        captured_at=abgleich_raw.get("captured_at"),
        text_fingerprint=abgleich_raw.get("text_fingerprint"),
        text_blob=abgleich_raw.get("text_blob"),
        bb_external_id=abgleich_raw.get("bb_external_id") or item.bb_external_id,
        counterparty_name=abgleich_raw.get("counterparty_name") or item.counterparty_name,
        counterparty_iban=abgleich_raw.get("counterparty_iban") or item.counterparty_iban,
        purpose=abgleich_raw.get("purpose") or item.purpose,
        account_holder_name=abgleich_raw.get("account_holder_name") or item.own_account_holder,
        bank_candidates=_candidates(abgleich_raw.get("bank_candidates")),
        entity_candidates=_candidates(abgleich_raw.get("entity_candidates")),
        invoice_candidates=_candidates(abgleich_raw.get("invoice_candidates")),
    )

    signals = dict(item.field_signals or entscheidung_raw.get("field_signals") or {})
    entscheidung = PaymentEntscheidungDTO(
        entity_kind=item.entity_kind or entscheidung_raw.get("entity_kind"),
        entity_id=str(item.entity_id) if item.entity_id else entscheidung_raw.get("entity_id"),
        entity_label=entity_label,
        bank_account_id=str(item.bank_account_id) if item.bank_account_id else entscheidung_raw.get("bank_account_id"),
        invoice_id=str(item.invoice_id) if item.invoice_id else entscheidung_raw.get("invoice_id"),
        invoice_nr_extracted=item.invoice_nr_extracted or entscheidung_raw.get("invoice_nr_extracted"),
        invoice_match_confidence=float(item.invoice_match_confidence) if item.invoice_match_confidence is not None else entscheidung_raw.get("invoice_match_confidence"),
        match_source=entscheidung_raw.get("match_source") or (item.matching_reasons or {}).get("match_source") if isinstance(item.matching_reasons, dict) else None,
        match_score=float(signals.get("entity_match", {}).get("score")) if isinstance(signals.get("entity_match"), dict) else entscheidung_raw.get("match_score"),
        matching_status=item.matching_status,
        commit_eligible=bool(item.commit_eligible),
        review_complete=bool(item.entity_kind and item.entity_id and item.bank_account_id),
        manual_override=bool(entscheidung_raw.get("manual_override")),
        match_candidates=_candidates(entscheidung_raw.get("match_candidates") or (item.matching_reasons or {}).get("match_candidates") if isinstance(item.matching_reasons, dict) else None),
        suggested_bank_account=item.suggested_bank_account,
        field_signals=signals,
        blocking_reasons=list(item.blocking_reasons or []),
        invoice_entity_conflict=bool(entscheidung_raw.get("invoice_entity_conflict")),
    )

    ziel = build_payment_ziel_dto(db, item)
    return PaymentClassificationBundleDTO(
        abgleich=abgleich,
        entscheidung=entscheidung,
        ziel=ziel,
        matching_reasons=compose_matching_reasons_for_api(item),
        payment_matching_preview=build_payment_matching_preview(db, item),
    )
