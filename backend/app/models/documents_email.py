"""Mailbox V2 storage models for classified/matched email views."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class DocumentsEmail(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_emails"

    id: Mapped[uuid.UUID] = uuid_pk()
    mailbox: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    message_id_o365: Mapped[str] = mapped_column(String(255), nullable=False)
    internet_message_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    conversation_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    thread_key: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)

    folder_id_o365: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    folder_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    direction: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sender_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sender_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    subject_normalized: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    body_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    body_html: Mapped[str | None] = mapped_column(Text, nullable=True)

    message_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    has_attachments: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    classification_type: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    entity_kind: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    mandant_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)
    mandant_contact_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)
    matching_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    processing_state: Mapped[str] = mapped_column(String(24), nullable=False, default="committed", index=True)
    classification_snapshot_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    source_storage_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)

    __table_args__ = (
        UniqueConstraint("mailbox", "message_id_o365", name="uq_documents_emails_mailbox_message"),
        Index("ix_documents_emails_folder_date", "folder_id_o365", "message_date"),
    )


class DocumentsEmailFolder(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_email_folders"

    id: Mapped[uuid.UUID] = uuid_pk()
    mailbox: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    folder_id_o365: Mapped[str] = mapped_column(String(255), nullable=False)
    parent_folder_id_o365: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    relative_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_selectable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    message_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latest_message_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("mailbox", "folder_id_o365", name="uq_documents_email_folders_mailbox_folder"),
        Index("ix_documents_email_folders_mailbox_path", "mailbox", "relative_path"),
    )


class DocumentsEmailRecipient(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_email_recipients"

    id: Mapped[uuid.UUID] = uuid_pk()
    email_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents_emails.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    recipient_type: Mapped[str] = mapped_column(String(8), nullable=False)
    recipient_email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    recipient_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    __table_args__ = (
        Index("ix_documents_email_recipients_email_type", "email_id", "recipient_type"),
    )


class DocumentsEmailAttachment(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_email_attachments"

    id: Mapped[uuid.UUID] = uuid_pk()
    email_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents_emails.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attachment_name: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    document_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)
    storage_path: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("email_id", "file_hash", name="uq_documents_email_attachment_hash_per_mail"),
    )


class DocumentsEmailMatch(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_email_matches"

    id: Mapped[uuid.UUID] = uuid_pk()
    email_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents_emails.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)

    __table_args__ = (
        Index("ix_documents_email_matches_entity_lookup", "entity_type", "entity_id"),
    )


class DocumentsEmailThread(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_email_threads"

    id: Mapped[uuid.UUID] = uuid_pk()
    mailbox: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    thread_key: Mapped[str] = mapped_column(String(255), nullable=False)
    subject_normalized: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    last_message_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    message_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    participants_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        UniqueConstraint("mailbox", "thread_key", name="uq_documents_email_threads_mailbox_key"),
    )
