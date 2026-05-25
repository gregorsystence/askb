"""Invoice attachment (Rechnungsanhang) domain metadata."""
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class DocumentInvoiceAttachment(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_invoices_attachments"

    id: Mapped[uuid.UUID] = uuid_pk()
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents_invoices.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents_suscheine.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    storage_data_table: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="documents_invoices_attachments",
        index=True,
    )
    file_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    original_filename: Mapped[str | None] = mapped_column(String(512), nullable=True)
    new_filename: Mapped[str | None] = mapped_column(String(512), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source_file_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    source_original_filename: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    invoice_nr: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    bestellnummer: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    projektnummer: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    kostenart: Mapped[str | None] = mapped_column(String(64), nullable=True)
    value_net_euro: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EUR")
    line_items: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    ocr_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    invoice_text_german: Mapped[str | None] = mapped_column(Text, nullable=True)
    classification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="not_finalized", index=True)
    source_stage_attachment_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)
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
        Index("ix_documents_invoices_attachments_mailbox_message", "mailbox", "message_id_o365"),
    )
