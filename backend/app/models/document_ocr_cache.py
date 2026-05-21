"""Global OCR text cache keyed by content hash."""
from __future__ import annotations

import uuid

from datetime import datetime

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import TimestampMixin, uuid_pk


class DocumentOcrCache(Base, TimestampMixin):
    __tablename__ = "document_ocr_cache"

    id: Mapped[uuid.UUID] = uuid_pk()
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    text_original: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_german: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    vision_flags: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    file_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)


class DocumentReclassifyAudit(Base):
    __tablename__ = "document_reclassify_audit"

    id: Mapped[uuid.UUID] = uuid_pk()
    scope: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    target_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    old_document_type_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    new_document_type_code: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    payload_snapshot: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
