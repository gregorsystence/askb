"""Payments stage orchestration (no heuristics — delegates to payment_bool)."""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.finanzen import AccountPayment, PaymentToClassify, PaymentsStageItem, PaymentsStageRun
from app.finanzen.payments.csv_reference_match import finalize_csv_references_on_commit, get_linked_csv_reference
from app.services.payment_stage_matching_contract import read_entscheidung
from app.services.matchers.payment_bool import (
    PaymentContext,
    apply_decision_to_stage_item_contract,
    evaluate_payment,
)


def sync_payment_account_holder(db: Session, item: PaymentsStageItem) -> None:
    """Fill Kontoinhaber when empty — separate from matched Entität."""
    if str(getattr(item, "account_holder_name", None) or "").strip():
        return
    csv_ref = get_linked_csv_reference(db, queue_id=item.queue_id, bb_payload=item.bb_payload)
    if csv_ref and str(csv_ref.account_holder_name or "").strip():
        item.account_holder_name = str(csv_ref.account_holder_name).strip()
        return
    suggested = item.suggested_bank_account or {}
    if str(suggested.get("account_holder_name") or "").strip():
        item.account_holder_name = str(suggested["account_holder_name"]).strip()
        return
    if str(item.counterparty_name or "").strip():
        item.account_holder_name = str(item.counterparty_name).strip()


def apply_decision_to_stage_item(item: PaymentsStageItem, decision, *, db: Session | None = None) -> None:
    item.own_iban = decision.own_iban
    item.own_bic = decision.own_bic
    item.own_account_holder = decision.own_account_holder
    item.entity_kind = decision.entity_kind
    item.entity_id = decision.entity_id
    item.entity_role = decision.entity_role
    item.bank_account_id = decision.bank_account_id
    item.invoice_id = decision.invoice_id
    item.invoice_nr_extracted = decision.invoice_nr_extracted
    item.invoice_match_confidence = decision.invoice_match_confidence
    item.suggested_bank_account = decision.suggested_bank_account
    item.matching_status = decision.matching_status
    item.matching_reasons = decision.matching_reasons
    item.field_signals = decision.field_signals
    item.commit_eligible = decision.commit_eligible
    item.blocking_reasons = decision.blocking_reasons or None
    item.processing_state = "ready"
    apply_decision_to_stage_item_contract(item, decision)
    if db is not None:
        sync_payment_account_holder(db, item)


def classify_queue_row(
    db: Session,
    *,
    run: PaymentsStageRun,
    queue_row: PaymentToClassify,
    mandant_id: UUID | None = None,
) -> PaymentsStageItem | None:
    ctx = PaymentContext(
        counterparty_name=queue_row.counterparty_name,
        counterparty_iban=queue_row.counterparty_iban,
        counterparty_bic=queue_row.counterparty_bic,
        direction=queue_row.direction,
        purpose=queue_row.purpose,
        bb_payload=queue_row.raw_payload,
        mandant_id=mandant_id or queue_row.mandant_id,
    )
    decision = evaluate_payment(ctx, db)
    item = PaymentsStageItem(
        run_id=run.id,
        queue_id=queue_row.id,
        bb_external_id=queue_row.bb_external_id,
        booking_date=queue_row.booking_date,
        value_date=queue_row.value_date,
        amount=queue_row.amount,
        currency=queue_row.currency,
        direction=queue_row.direction,
        counterparty_name=queue_row.counterparty_name,
        counterparty_iban=queue_row.counterparty_iban,
        counterparty_bic=queue_row.counterparty_bic,
        purpose=queue_row.purpose,
        bb_payload=queue_row.raw_payload,
    )
    apply_decision_to_stage_item(item, decision, db=db)
    db.add(item)
    db.flush()
    return item


def reclassify_stage_item(db: Session, *, item: PaymentsStageItem, mandant_id: UUID | None = None) -> None:
    kind = str(item.entity_kind or "").strip()
    has_kind_override = bool(kind and kind not in {"", "unknown"})
    entscheidung = read_entscheidung(item)
    prematch_contact_id = entscheidung.get("prematch_contact_id")
    contact_override_id = None
    if prematch_contact_id:
        try:
            contact_override_id = UUID(str(prematch_contact_id))
        except (ValueError, TypeError):
            contact_override_id = None
    ctx = PaymentContext(
        counterparty_name=item.counterparty_name,
        counterparty_iban=item.counterparty_iban,
        counterparty_bic=item.counterparty_bic,
        direction=item.direction,
        purpose=item.purpose,
        bb_payload=item.bb_payload,
        mandant_id=mandant_id,
        entity_kind_override=item.entity_kind if has_kind_override else None,
        entity_id_override=item.entity_id if item.entity_id else None,
        bank_account_id_override=item.bank_account_id,
        invoice_id_override=item.invoice_id,
        prematch_contact_id_override=contact_override_id if bool(entscheidung.get("manual_contact_override")) else None,
        prematch_contact_label_override=entscheidung.get("prematch_contact_label"),
        prematch_contact_manual_override=bool(entscheidung.get("manual_contact_override")),
    )
    decision = evaluate_payment(ctx, db)
    apply_decision_to_stage_item(item, decision, db=db)


def commit_payment_classification(db: Session, stage_item: PaymentsStageItem) -> bool:
    if not stage_item.commit_eligible:
        return False
    payment = AccountPayment(
        booking_date=stage_item.booking_date,
        value_date=stage_item.value_date,
        amount=stage_item.amount,
        currency=stage_item.currency,
        direction=stage_item.direction,
        counterparty_name=stage_item.counterparty_name,
        counterparty_iban=stage_item.counterparty_iban,
        counterparty_bic=stage_item.counterparty_bic,
        account_holder_name=stage_item.account_holder_name,
        own_iban=stage_item.own_iban,
        own_bic=stage_item.own_bic,
        own_account_holder=stage_item.own_account_holder,
        purpose=stage_item.purpose,
        entity_kind=stage_item.entity_kind,
        entity_id=stage_item.entity_id,
        entity_role=stage_item.entity_role,
        bank_account_id=stage_item.bank_account_id,
        invoice_id=stage_item.invoice_id,
        invoice_nr_extracted=stage_item.invoice_nr_extracted,
        bb_posting_account=getattr(stage_item, "bb_posting_account", None),
        bb_external_id=stage_item.bb_external_id,
        bb_payload=stage_item.bb_payload,
        matching_status=stage_item.matching_status,
        matching_reasons=stage_item.matching_reasons,
        stage_item_id=stage_item.id,
    )
    db.add(payment)
    db.flush()
    payment.bb_payload = finalize_csv_references_on_commit(
        db,
        queue_id=stage_item.queue_id,
        account_payment_id=payment.id,
        bb_payload=stage_item.bb_payload,
    )
    stage_item.deleted_at = datetime.now(UTC)
    if stage_item.queue_id:
        queue = db.get(PaymentToClassify, stage_item.queue_id)
        if queue:
            queue.status = "committed"
    return True
