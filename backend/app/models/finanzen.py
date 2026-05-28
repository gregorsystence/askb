"""Finanzen / Steuer models: payments queue, stage, accounts, finanzamt."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class PaymentToClassify(Base, TimestampMixin):
    __tablename__ = "payments_to_classify"

    id: Mapped[uuid.UUID] = uuid_pk()
    bb_external_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    booking_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    value_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="EUR")
    direction: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    counterparty_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    counterparty_iban: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    counterparty_bic: Mapped[str | None] = mapped_column(String(32), nullable=True)
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True)
    mandant_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("mandants.id", ondelete="SET NULL"), nullable=True, index=True
    )
    raw_payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    import_batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", index=True)
    stage_item_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("bb_external_id", "import_batch_id", name="uq_payments_to_classify_bb_batch"),
        Index("ix_payments_to_classify_status_booking", "status", "booking_date"),
    )


class PaymentsImportState(Base, TimestampMixin):
    __tablename__ = "payments_import_state"

    id: Mapped[uuid.UUID] = uuid_pk()
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="buchhaltungsbutler", unique=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    lock_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    meta: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class PaymentsStageRun(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "payments_stage_runs"

    id: Mapped[uuid.UUID] = uuid_pk()
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued", index=True)
    mode: Mapped[str] = mapped_column(String(24), nullable=False, default="delta")
    filters_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    cursor_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_inserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class PaymentsStageItem(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "payments_stage_items"

    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("payments_stage_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    queue_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("payments_to_classify.id", ondelete="SET NULL"), nullable=True, index=True
    )
    bb_external_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    booking_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    value_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="EUR")
    direction: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    counterparty_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    counterparty_iban: Mapped[str | None] = mapped_column(String(64), nullable=True)
    counterparty_bic: Mapped[str | None] = mapped_column(String(32), nullable=True)
    account_holder_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True)
    own_iban: Mapped[str | None] = mapped_column(String(64), nullable=True)
    own_bic: Mapped[str | None] = mapped_column(String(32), nullable=True)
    own_account_holder: Mapped[str | None] = mapped_column(String(255), nullable=True)
    own_bank_account_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("banking_accounts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    entity_kind: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)
    entity_role: Mapped[str | None] = mapped_column(String(16), nullable=True)
    bank_account_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("banking_accounts.id", ondelete="SET NULL"), nullable=True
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("documents_invoices.id", ondelete="SET NULL"), nullable=True, index=True
    )
    invoice_nr_extracted: Mapped[str | None] = mapped_column(String(128), nullable=True)
    invoice_match_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 3), nullable=True)
    bb_posting_account: Mapped[str | None] = mapped_column(String(16), nullable=True)
    suggested_bank_account: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    matching_status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", index=True)
    matching_reasons: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    field_signals: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    bb_payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    commit_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    blocking_reasons: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    processing_state: Mapped[str] = mapped_column(String(24), nullable=False, default="ready", index=True)


class PaymentPostingAccount(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "payment_posting_accounts"

    id: Mapped[uuid.UUID] = uuid_pk()
    account_number: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    label_de: Mapped[str] = mapped_column(String(255), nullable=False)
    label_short: Mapped[str | None] = mapped_column(String(64), nullable=True)
    description_de: Mapped[str | None] = mapped_column(Text, nullable=True)
    direction: Mapped[str] = mapped_column(String(16), nullable=False, default="both")
    entity_kinds: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    purpose_patterns: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    is_top_match: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class AccountPayment(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "banking_account_payments"

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    value_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="EUR")
    direction: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    counterparty_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    counterparty_iban: Mapped[str | None] = mapped_column(String(64), nullable=True)
    counterparty_bic: Mapped[str | None] = mapped_column(String(32), nullable=True)
    account_holder_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    own_iban: Mapped[str | None] = mapped_column(String(64), nullable=True)
    own_bic: Mapped[str | None] = mapped_column(String(32), nullable=True)
    own_account_holder: Mapped[str | None] = mapped_column(String(255), nullable=True)
    own_bank_account_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("banking_accounts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True)
    entity_kind: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)
    entity_role: Mapped[str | None] = mapped_column(String(16), nullable=True)
    bank_account_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("banking_accounts.id", ondelete="SET NULL"), nullable=True
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("documents_invoices.id", ondelete="SET NULL"), nullable=True, index=True
    )
    invoice_nr_extracted: Mapped[str | None] = mapped_column(String(128), nullable=True)
    bb_posting_account: Mapped[str | None] = mapped_column(String(16), nullable=True)
    bb_external_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    bb_payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    matching_status: Mapped[str] = mapped_column(String(24), nullable=False, default="matched", index=True)
    matching_reasons: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    mandant_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("mandants.id", ondelete="SET NULL"), nullable=True, index=True
    )
    stage_item_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("payments_stage_items.id", ondelete="SET NULL"), nullable=True
    )


class Finanzamt(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "finanzamt"

    id: Mapped[uuid.UUID] = uuid_pk()
    mandant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("mandants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    name_normalized: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    company: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mobile_phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fax_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    street: Mapped[str | None] = mapped_column(Text, nullable=True)
    house_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    country: Mapped[str | None] = mapped_column(String(128), nullable=True)
    file_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    tax_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class FinanzamtContact(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "finanzamt_contacts"

    id: Mapped[uuid.UUID] = uuid_pk()
    finanzamt_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("finanzamt.id", ondelete="CASCADE"), nullable=False, index=True
    )
    first_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    position: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (
        Index("ix_finanzamt_contacts_name", "last_name", "first_name"),
        Index("ix_finanzamt_contacts_email", "email"),
    )


class DocumentFinanzamt(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_finanzamt"

    id: Mapped[uuid.UUID] = uuid_pk()
    mandant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("mandants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    document_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    doc_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    storage_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    mail_stage_attachment_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("mail_stage_attachments.id", ondelete="SET NULL"), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    meta: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class FinanzamtCase(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "finanzamt_cases"

    id: Mapped[uuid.UUID] = uuid_pk()
    mandant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("mandants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="open", index=True)
    deadline: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("finanzamt_contacts.id", ondelete="SET NULL"), nullable=True
    )


class BbInvoiceSyncRun(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "bb_invoice_sync_runs"

    id: Mapped[uuid.UUID] = uuid_pk()
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued", index=True)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    filters_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    total_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_ok: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cursor_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class BbInvoiceSyncRunItem(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "bb_invoice_sync_run_items"

    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("bb_invoice_sync_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("documents_invoices.id", ondelete="CASCADE"), nullable=False
    )
    invoice_nr: Mapped[str | None] = mapped_column(String(128), nullable=True)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    envelope_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class PaymentsCsvReference(Base, TimestampMixin):
    __tablename__ = "payments_csv_reference"

    id: Mapped[uuid.UUID] = uuid_pk()
    import_batch_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    source_bank_profile: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    csv_row_no: Mapped[int] = mapped_column(Integer, nullable=False)
    row_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    booking_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    value_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    signed_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="EUR")
    direction: Mapped[str | None] = mapped_column(String(16), nullable=True)
    counterparty_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    counterparty_iban: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    counterparty_bic: Mapped[str | None] = mapped_column(String(32), nullable=True)
    account_holder_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    own_iban: Mapped[str | None] = mapped_column(String(64), nullable=True)
    own_account_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True)
    transaction_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    customer_reference: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    creditor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mandate_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    raw_csv_row: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    column_mapping: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    match_status: Mapped[str] = mapped_column(String(24), nullable=False, default="unmatched", index=True)
    match_method: Mapped[str | None] = mapped_column(String(32), nullable=True)
    match_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 3), nullable=True)
    matched_queue_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("payments_to_classify.id", ondelete="SET NULL"), nullable=True, index=True
    )
    matched_account_payment_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("banking_account_payments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    enriched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    match_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("import_batch_id", "row_fingerprint", name="uq_payments_csv_ref_batch_fingerprint"),
        Index("ix_payments_csv_ref_booking_amount", "booking_date", "amount"),
    )


__all__ = [
    "AccountPayment",
    "BbInvoiceSyncRun",
    "BbInvoiceSyncRunItem",
    "DocumentFinanzamt",
    "Finanzamt",
    "FinanzamtCase",
    "FinanzamtContact",
    "PaymentToClassify",
    "PaymentsCsvReference",
    "PaymentsImportState",
    "PaymentsStageItem",
    "PaymentsStageRun",
]
