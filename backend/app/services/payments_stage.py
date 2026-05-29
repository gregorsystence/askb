"""Payments stage orchestration (no heuristics — delegates to payment_bool)."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.finanzen import AccountPayment, PaymentToClassify, PaymentsStageItem, PaymentsStageRun
from app.finanzen.payments.csv_reference_match import (
    finalize_csv_references_on_commit,
    get_linked_csv_reference,
    try_auto_enrich_queue_from_csv,
)
from app.finanzen.payments.house_accounts import resolve_own_account_for_item
from app.services.payment_stage_matching_contract import (
    payment_commit_eligible,
    read_entscheidung,
    sanitize_payment_blocking_reasons,
)
from app.services.payment_bank_state import sync_stage_item_bank_link
from app.services.payment_posting_match import sync_stage_item_posting_account
from app.services.matchers.payment_bool import (
    PaymentContext,
    apply_decision_to_stage_item_contract,
    evaluate_payment,
    resolve_payment_bank_account_id,
)

CommitResult = Literal["committed", "already_committed", "skipped"]


def find_existing_committed_payment(db: Session, *, stage_item_id: UUID | None, bb_external_id: str | None) -> AccountPayment | None:
    if stage_item_id:
        row = db.execute(
            select(AccountPayment).where(
                AccountPayment.stage_item_id == stage_item_id,
                AccountPayment.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if row:
            return row
    ext = str(bb_external_id or "").strip()
    if ext:
        row = db.execute(
            select(AccountPayment).where(
                AccountPayment.bb_external_id == ext,
                AccountPayment.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if row:
            return row
    return None


def _finalize_stage_after_commit(db: Session, stage_item: PaymentsStageItem, payment: AccountPayment) -> None:
    payment.bb_payload = finalize_csv_references_on_commit(
        db,
        queue_id=stage_item.queue_id,
        account_payment_id=payment.id,
        bb_payload=stage_item.bb_payload,
    )
    if stage_item.deleted_at is None:
        stage_item.deleted_at = datetime.now(UTC)
    if stage_item.queue_id:
        queue = db.get(PaymentToClassify, stage_item.queue_id)
        if queue:
            queue.status = "committed"
            queue.stage_item_id = None
            queue.last_error = None


def sync_payment_account_holder(db: Session, item: PaymentsStageItem) -> None:
    """Fill counterparty bank account holder when CSV/IBAN provides a distinct name."""
    if str(getattr(item, "account_holder_name", None) or "").strip():
        return
    csv_ref = get_linked_csv_reference(db, queue_id=item.queue_id, bb_payload=item.bb_payload)
    if csv_ref and str(csv_ref.account_holder_name or "").strip():
        holder = str(csv_ref.account_holder_name).strip()
        counterparty = str(item.counterparty_name or "").strip()
        if not counterparty or holder.lower() != counterparty.lower():
            item.account_holder_name = holder
        return
    suggested = item.suggested_bank_account or {}
    if str(suggested.get("account_holder_name") or "").strip():
        holder = str(suggested["account_holder_name"]).strip()
        counterparty = str(item.counterparty_name or "").strip()
        if not counterparty or holder.lower() != counterparty.lower():
            item.account_holder_name = holder


def sync_payment_own_account_holder(db: Session, item: PaymentsStageItem) -> None:
    """Fill own account label from CSV when matcher did not resolve a banking_accounts row."""
    if str(getattr(item, "own_account_holder", None) or "").strip():
        return
    csv_ref = get_linked_csv_reference(db, queue_id=item.queue_id, bb_payload=item.bb_payload)
    if csv_ref and str(csv_ref.own_account_label or "").strip():
        item.own_account_holder = str(csv_ref.own_account_label).strip()


def sync_payment_own_iban(db: Session, item: PaymentsStageItem) -> None:
    """Fill own house account IBAN from CSV reference or profile fallback."""
    resolved = resolve_own_account_for_item(db, queue_id=item.queue_id, bb_payload=item.bb_payload)
    if not resolved:
        return
    if resolved.own_iban and not str(getattr(item, "own_iban", None) or "").strip():
        item.own_iban = resolved.own_iban
    if resolved.own_bic and not str(getattr(item, "own_bic", None) or "").strip():
        item.own_bic = resolved.own_bic
    if resolved.own_account_holder and not str(getattr(item, "own_account_holder", None) or "").strip():
        item.own_account_holder = resolved.own_account_holder
    if resolved.source:
        payload = dict(item.bb_payload or {})
        meta = dict(payload.get("own_account_meta") or {})
        meta["source"] = resolved.source
        payload["own_account_meta"] = meta
        item.bb_payload = payload


def _resolve_context_own_iban(db: Session, item: PaymentsStageItem) -> str | None:
    if str(getattr(item, "own_iban", None) or "").strip():
        return str(item.own_iban).strip()
    resolved = resolve_own_account_for_item(db, queue_id=item.queue_id, bb_payload=item.bb_payload)
    return resolved.own_iban if resolved and resolved.own_iban else None


def enrich_payment_row_csv_for_house_bank(db: Session, item) -> None:
    """Attach csv_source_bank_profile from CSV reference when missing."""
    payload = dict(getattr(item, "bb_payload", None) or {})
    if str(payload.get("csv_source_bank_profile") or "").strip():
        return
    from app.finanzen.payments.csv_reference_match import (
        enrich_bb_payload_from_csv_ref,
        find_csv_ref_for_payment_row,
    )

    ref, link_source = find_csv_ref_for_payment_row(db, item)
    if not ref:
        return
    item.bb_payload = enrich_bb_payload_from_csv_ref(
        payload,
        ref,
        link_source=link_source or "house_bank",
    )


def sync_payment_own_house_bank(db: Session, item: PaymentsStageItem) -> None:
    """Link stage/committed row to mandant house banking_accounts (N26/DKB)."""
    from app.finanzen.payments.house_accounts import apply_own_house_bank_to_target, resolve_own_house_bank

    enrich_payment_row_csv_for_house_bank(db, item)
    if item.own_bank_account_id:
        return
    resolution = resolve_own_house_bank(
        db,
        own_iban=getattr(item, "own_iban", None),
        queue_id=item.queue_id,
        bb_payload=item.bb_payload,
    )
    if resolution:
        apply_own_house_bank_to_target(item, resolution)


def apply_decision_to_stage_item(item: PaymentsStageItem, decision, *, db: Session | None = None) -> None:
    item.own_iban = decision.own_iban
    item.own_bic = decision.own_bic
    item.own_account_holder = decision.own_account_holder
    item.own_bank_account_id = getattr(decision, "own_bank_account_id", None)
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
    item.bb_posting_account = decision.bb_posting_account
    apply_decision_to_stage_item_contract(item, decision)
    if db is not None:
        sync_stage_item_bank_link(db, item)
        sync_stage_item_posting_account(db, item)
        item.blocking_reasons = sanitize_payment_blocking_reasons(item.blocking_reasons) or None
        item.commit_eligible = payment_commit_eligible(item)
        sync_payment_own_account_holder(db, item)
        sync_payment_own_iban(db, item)
        sync_payment_own_house_bank(db, item)
        sync_payment_account_holder(db, item)


def classify_queue_row(
    db: Session,
    *,
    run: PaymentsStageRun,
    queue_row: PaymentToClassify,
    mandant_id: UUID | None = None,
) -> PaymentsStageItem | None:
    temp_payload = dict(queue_row.raw_payload or {})
    csv_ref = get_linked_csv_reference(db, queue_id=queue_row.id, bb_payload=temp_payload)
    if csv_ref is None:
        csv_ref = try_auto_enrich_queue_from_csv(db, queue_row)
        temp_payload = dict(queue_row.raw_payload or temp_payload)
    if csv_ref:
        if csv_ref.own_iban:
            temp_payload.setdefault("csv_own_iban", csv_ref.own_iban)
        temp_payload.setdefault("csv_source_bank_profile", csv_ref.source_bank_profile)
        if csv_ref.own_account_label:
            temp_payload.setdefault("csv_own_account_label", csv_ref.own_account_label)
        if csv_ref.transaction_type:
            temp_payload.setdefault("csv_transaction_type", csv_ref.transaction_type)

    pre_item = PaymentsStageItem(
        queue_id=queue_row.id,
        bb_payload=temp_payload,
    )
    own_iban = _resolve_context_own_iban(db, pre_item)

    ctx = PaymentContext(
        counterparty_name=queue_row.counterparty_name,
        counterparty_iban=queue_row.counterparty_iban,
        counterparty_bic=queue_row.counterparty_bic,
        direction=queue_row.direction,
        purpose=queue_row.purpose,
        bb_payload=temp_payload,
        mandant_id=mandant_id or queue_row.mandant_id,
        own_iban=own_iban,
        queue_id=queue_row.id,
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
        bb_payload=temp_payload,
    )
    apply_decision_to_stage_item(item, decision, db=db)
    db.add(item)
    db.flush()
    return item


def reclassify_stage_item(db: Session, *, item: PaymentsStageItem, mandant_id: UUID | None = None) -> None:
    kind = str(item.entity_kind or "").strip()
    has_kind_override = bool(kind and kind not in {"", "unknown"})
    entscheidung = read_entscheidung(item)
    manual_entity = bool(entscheidung.get("manual_override"))
    prematch_contact_id = entscheidung.get("prematch_contact_id")
    contact_override_id = None
    if prematch_contact_id:
        try:
            contact_override_id = UUID(str(prematch_contact_id))
        except (ValueError, TypeError):
            contact_override_id = None
    manual_posting = bool(entscheidung.get("manual_posting_override"))
    sync_payment_account_holder(db, item)
    own_iban = _resolve_context_own_iban(db, item)
    ctx = PaymentContext(
        counterparty_name=item.counterparty_name,
        counterparty_iban=item.counterparty_iban,
        counterparty_bic=item.counterparty_bic,
        direction=item.direction,
        purpose=item.purpose,
        bb_payload=item.bb_payload,
        mandant_id=mandant_id,
        own_iban=own_iban,
        queue_id=item.queue_id,
        account_holder_name=item.account_holder_name,
        entity_kind_override=item.entity_kind if manual_entity and has_kind_override else None,
        entity_id_override=item.entity_id if manual_entity and item.entity_id else None,
        bank_account_id_override=item.bank_account_id,
        invoice_id_override=item.invoice_id,
        prematch_contact_id_override=contact_override_id if bool(entscheidung.get("manual_contact_override")) else None,
        prematch_contact_label_override=entscheidung.get("prematch_contact_label"),
        prematch_contact_manual_override=bool(entscheidung.get("manual_contact_override")),
        existing_entscheidung=entscheidung,
        bb_posting_account_override=item.bb_posting_account if manual_posting else None,
        bb_posting_account_manual_override=manual_posting,
    )
    decision = evaluate_payment(ctx, db)
    apply_decision_to_stage_item(item, decision, db=db)


def commit_payment_classification(db: Session, stage_item: PaymentsStageItem) -> CommitResult:
    existing = find_existing_committed_payment(
        db,
        stage_item_id=stage_item.id,
        bb_external_id=stage_item.bb_external_id,
    )
    if existing is not None:
        _finalize_stage_after_commit(db, stage_item, existing)
        return "already_committed"

    if not payment_commit_eligible(stage_item):
        return "skipped"

    sync_stage_item_bank_link(db, stage_item)
    sync_payment_own_house_bank(db, stage_item)
    resolved_bank_id = resolve_payment_bank_account_id(
        db,
        bank_account_id=stage_item.bank_account_id,
        counterparty_iban=stage_item.counterparty_iban,
        counterparty_bic=stage_item.counterparty_bic,
        account_holder_name=stage_item.account_holder_name,
        entity_kind=stage_item.entity_kind,
        entity_id=stage_item.entity_id,
        suggested_bank_account=stage_item.suggested_bank_account,
    )

    commit_mandant_id = None
    if stage_item.own_bank_account_id:
        from app.models.banking_account import BankingAccount

        own_bank = db.get(BankingAccount, stage_item.own_bank_account_id)
        if own_bank and str(own_bank.owner_kind or "").strip().lower() == "mandant":
            commit_mandant_id = own_bank.owner_id

    payment = AccountPayment(
        id=uuid.uuid4(),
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
        own_bank_account_id=stage_item.own_bank_account_id,
        purpose=stage_item.purpose,
        entity_kind=stage_item.entity_kind,
        entity_id=stage_item.entity_id,
        entity_role=stage_item.entity_role,
        bank_account_id=resolved_bank_id,
        invoice_id=stage_item.invoice_id,
        invoice_nr_extracted=stage_item.invoice_nr_extracted,
        bb_posting_account=getattr(stage_item, "bb_posting_account", None),
        bb_external_id=stage_item.bb_external_id,
        bb_payload=stage_item.bb_payload,
        matching_status=stage_item.matching_status,
        matching_reasons=stage_item.matching_reasons,
        mandant_id=commit_mandant_id,
        stage_item_id=stage_item.id,
    )
    db.add(payment)
    try:
        db.flush()
    except IntegrityError:
        existing = find_existing_committed_payment(
            db,
            stage_item_id=stage_item.id,
            bb_external_id=stage_item.bb_external_id,
        )
        if existing is None:
            raise
        _finalize_stage_after_commit(db, stage_item, existing)
        return "already_committed"

    _finalize_stage_after_commit(db, stage_item, payment)
    return "committed"
