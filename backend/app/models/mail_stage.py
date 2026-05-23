"""Stage-1 mailbox import models (mail headers + attachments)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class MailStageRun(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "mail_stage_runs"

    id: Mapped[uuid.UUID] = uuid_pk()
    mailbox: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued", index=True)
    mode: Mapped[str] = mapped_column(String(24), nullable=False, default="full")
    next_link: Mapped[str | None] = mapped_column(Text, nullable=True)
    current_folder_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    current_folder_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    total_folders: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_folders: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_messages_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_messages_with_attachments: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_inserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_already_present: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_message_received_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_mail_stage_runs_status_created", "status", "created_at"),
    )


class MailStageItem(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "mail_stage_items"

    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("mail_stage_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    mailbox: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    message_id: Mapped[str] = mapped_column(String(255), nullable=False)
    internet_message_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    conversation_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    source_folder_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    source_folder_name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    source_folder_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    graph_parent_folder_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    sender_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sender_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    received_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sent_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    body_preview: Mapped[str | None] = mapped_column(Text, nullable=True)
    body_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    body_html: Mapped[str | None] = mapped_column(Text, nullable=True)
    body_content_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    signature_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    classification_type: Mapped[str] = mapped_column(String(64), nullable=False, default="sonstiges")
    entity_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")
    prematch_entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prematch_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    prematch_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    prematch_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    matching_status: Mapped[str] = mapped_column(String(32), nullable=False, default="needs_review")
    matching_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    matching_quality: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    matching_reasons: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    has_attachments: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    attachment_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processing_state: Mapped[str] = mapped_column(String(24), nullable=False, default="staged", index=True)
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("mailbox", "message_id", name="uq_mail_stage_items_mailbox_message"),
        Index("ix_mail_stage_items_sender_email", "sender_email"),
        Index("ix_mail_stage_items_classification_type", "classification_type"),
        Index("ix_mail_stage_items_entity_kind", "entity_kind"),
        Index("ix_mail_stage_items_matching_status", "matching_status"),
        Index("ix_mail_stage_items_processing_state", "processing_state"),
    )

class MailStageAttachment(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "mail_stage_attachments"

    id: Mapped[uuid.UUID] = uuid_pk()
    mail_stage_item_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("mail_stage_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attachment_name: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    storage_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    ocr_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocr_status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued", index=True)
    text_is_empty: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    extracted_features: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    extracted_classification: Mapped[str | None] = mapped_column(String(64), nullable=True)
    existing_document_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_duplicate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    exclude_from_commit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    exclude_reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        UniqueConstraint("mail_stage_item_id", "file_hash", name="uq_mail_stage_attachment_hash_per_item"),
        Index("ix_mail_stage_attachments_existing_document_id", "existing_document_id"),
        Index("ix_mail_stage_attachments_ocr_status", "ocr_status"),
    )


class MailStageMailboxState(Base, TimestampMixin):
    __tablename__ = "mail_stage_mailbox_states"

    id: Mapped[uuid.UUID] = uuid_pk()
    mailbox: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    cron_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cron_interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lock_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lock_acquired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_received_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_run_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    last_run_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class MailStageActionEvent(Base, TimestampMixin):
    __tablename__ = "mail_stage_action_events"

    id: Mapped[uuid.UUID] = uuid_pk()
    mail_stage_item_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("mail_stage_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    action_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    result_status: Mapped[str] = mapped_column(String(32), nullable=False, default="ok")
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        Index("ix_mail_stage_action_events_item_created", "mail_stage_item_id", "created_at"),
    )
