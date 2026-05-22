"""Work queue between mailbox metadata scan and stage classification."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import TimestampMixin, uuid_pk


class MailToClassify(Base, TimestampMixin):
    __tablename__ = "mail_to_classify"

    id: Mapped[uuid.UUID] = uuid_pk()
    mailbox: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    message_id_o365: Mapped[str] = mapped_column(String(255), nullable=False)
    internet_message_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    sender_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sender_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    direction: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    has_attachments: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_folder_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_folder_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", index=True)
    stage_item_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("mail_stage_items.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    known_storage_paths: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    known_attachment_hashes: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    last_mailbox_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("mailbox", "message_id_o365", name="uq_mail_to_classify_mailbox_message"),
        Index("ix_mail_to_classify_status_received", "status", "received_at"),
    )


__all__ = ["MailToClassify"]
