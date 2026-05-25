"""Invoice domain metadata linked to generic documents."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class DocumentInvoice(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_invoices"

    id: Mapped[uuid.UUID] = uuid_pk()
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents_suscheine.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    storage_data_table: Mapped[str] = mapped_column(String(64), nullable=False, default="documents_invoices", index=True)
    file_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    original_filename: Mapped[str | None] = mapped_column(String(512), nullable=True)
    new_filename: Mapped[str | None] = mapped_column(String(512), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source_file_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    source_original_filename: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sender_type: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    sender_reference_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    mandant_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)
    mandant_contact_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)
    invoice_type: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    paid_status: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    classification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="not_finalized", index=True)
    classification_status_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    classification_status_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_booked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    booked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    bb_sync_status: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    bb_last_push_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    bb_last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    bb_external_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    bb_present: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    bb_posting_account: Mapped[str | None] = mapped_column(String(16), nullable=True)
    bb_posting_account_remote: Mapped[str | None] = mapped_column(String(16), nullable=True)
    bb_posting_account_set: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    bb_paid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    bb_match_confidence: Mapped[str | None] = mapped_column(String(16), nullable=True)
    bb_last_pull_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    bb_last_action: Mapped[str | None] = mapped_column(String(64), nullable=True)
    bb_last_response: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    value_net_euro: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    value_vat_euro: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    value_vat_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    value_gross_euro: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EUR")
    invoices_text_original: Mapped[str | None] = mapped_column(Text, nullable=True)
    invoice_text_german: Mapped[str | None] = mapped_column(Text, nullable=True)
    policy_contract: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    policy_decision_version: Mapped[str | None] = mapped_column(String(48), nullable=True)
    tax_exchange: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    invoice_nr: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    tax_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    invoice_correct: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    invoice_correct_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    invoice_correct_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    invoice_correct_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    sender_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sender_firstname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sender_company: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sender_street: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sender_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sender_hausnr: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sender_plz: Mapped[str | None] = mapped_column(String(32), nullable=True)
    sender_city: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sender_country: Mapped[str | None] = mapped_column(String(128), nullable=True)

    recipient_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    recipient_firstname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    recipient_company: Mapped[str | None] = mapped_column(String(255), nullable=True)
    recipient_street: Mapped[str | None] = mapped_column(String(255), nullable=True)
    recipient_hausnr: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recipient_city: Mapped[str | None] = mapped_column(String(255), nullable=True)
    recipient_plz: Mapped[str | None] = mapped_column(String(32), nullable=True)
    recipient_country: Mapped[str | None] = mapped_column(String(128), nullable=True)

    source_stage_item_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)
    source_email_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents_emails.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    mailbox: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    message_id_o365: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("document_id", name="uq_documents_invoices_document_id"),
        Index("ix_documents_invoices_sender_invoice_type", "sender_type", "invoice_type"),
        Index("ix_documents_invoices_mailbox_message", "mailbox", "message_id_o365"),
    )
