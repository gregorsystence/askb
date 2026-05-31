"""Contract file metadata."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class DocumentContract(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_contracts"

    id: Mapped[uuid.UUID] = uuid_pk()
    storage_data_table: Mapped[str] = mapped_column(String(64), nullable=False, default="documents_contracts", index=True)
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
    contract_number: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    contract_part: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contract_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    contract_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    contract_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Contract family discriminator (werkvertrag/rahmenvertrag/nda/contract_amendment/...).
    contract_subtype: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    # Werkvertrag project / order reference (Projekt-Nr. / Bestell-Nr.).
    project_number: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    # Signature lifecycle: signed / unsigned / unknown + how it was detected.
    signature_status: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    signature_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Counterparty storage bucket: customers / contractors.
    party_bucket: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    # Contract value (Auftragswert / Vergütung) breakdown, symmetric to invoices/orders.
    value_net_euro: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    value_vat_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    value_vat_euro: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    value_gross_euro: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    # Hierarchy: amendment -> parent contract; signed copy supersedes unsigned one.
    parent_contract_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents_contracts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents_contracts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    is_superseded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    document_text_original: Mapped[str | None] = mapped_column(Text, nullable=True)
    document_text_german: Mapped[str | None] = mapped_column(Text, nullable=True)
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
        Index("ix_documents_contracts_mailbox_message", "mailbox", "message_id_o365"),
    )
