"""Final persisted mailbox storage for committed/classified messages."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class MailStorage(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "mail_storage"

    id: Mapped[uuid.UUID] = uuid_pk()
    id_intern: Mapped[str | None] = mapped_column(String(128), nullable=True)
    message_id_o365: Mapped[str] = mapped_column(String(255), nullable=False)
    internet_message_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    message_folder: Mapped[str | None] = mapped_column(String(255), nullable=True)
    message_sender_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    message_sender_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    message_empfaenger_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    message_subject: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    message_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    message_mailbox: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    message_attachments_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    message_send_date: Mapped[str | None] = mapped_column(String(64), nullable=True)
    message_received_date: Mapped[str | None] = mapped_column(String(64), nullable=True)
    message_classified_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    classification_type: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    entity_kind: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    matching_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    matching_quality: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    matching_reasons_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    processing_state: Mapped[str] = mapped_column(String(24), nullable=False, default="committed", index=True)
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    source_stage_item_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)

    __table_args__ = (
        UniqueConstraint("message_mailbox", "message_id_o365", name="uq_mail_storage_mailbox_message"),
        Index("ix_mail_storage_received_date", "message_received_date"),
    )


class MailStorageAttachment(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "mail_storage_attachments"

    id: Mapped[uuid.UUID] = uuid_pk()
    mail_storage_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("mail_storage.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attachment_name: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    storage_path: Mapped[str] = mapped_column(String(1024), nullable=False)

    ocr_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocr_status: Mapped[str | None] = mapped_column(String(24), nullable=True, index=True)
    text_is_empty: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    extracted_features_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    existing_document_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    is_duplicate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        UniqueConstraint("mail_storage_id", "file_hash", name="uq_mail_storage_attachment_hash_per_message"),
    )
