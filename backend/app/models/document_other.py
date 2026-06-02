"""Generic non-scheine document storage (mp3, audio, misc files)."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import BigInteger, Date, DateTime, Enum as SAEnum, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import DocumentSource, DocumentStatus, OwnerKind, ReviewStatus, SoftDeleteMixin, TimestampMixin, uuid_pk


class DocumentOther(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_other"

    id: Mapped[uuid.UUID] = uuid_pk()
    document_type_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_types.id", ondelete="RESTRICT"),
        nullable=False,
    )
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    new_filename: Mapped[str | None] = mapped_column(String(512), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    source_file_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    source_original_filename: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source: Mapped[str] = mapped_column(
        SAEnum(DocumentSource, name="document_source", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=DocumentSource.upload.value,
    )
    owner_kind: Mapped[str] = mapped_column(
        SAEnum(OwnerKind, name="owner_kind", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=OwnerKind.none.value,
    )
    owner_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    issue_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    reference_no: Mapped[str | None] = mapped_column(String(128), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sharepoint_item_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sharepoint_copy_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    sharepoint_copy_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sharepoint_copy_last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sharepoint_copy_last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sharepoint_copy_next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    document_group_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    page_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    import_item_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("import_items.id", ondelete="SET NULL"),
        nullable=True,
    )
    ocr_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    translation_text_de: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        SAEnum(DocumentStatus, name="document_status", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=DocumentStatus.uploaded.value,
    )
    review_status: Mapped[str] = mapped_column(
        SAEnum(ReviewStatus, name="review_status", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=ReviewStatus.imported.value,
    )
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- LLM-derived metadata + decoupled taxonomy (additive) -------------
    title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    document_modified_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Decoupled taxonomy reference (taxonomy tables never reference documents).
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents_categories.id", ondelete="SET NULL"),
        nullable=True,
    )
    keywords: Mapped[list[str] | None] = mapped_column(ARRAY(String(200)), nullable=True)

    __table_args__ = (
        Index("ix_documents_other_owner", "owner_kind", "owner_id"),
        Index("ix_documents_other_type_expiry", "document_type_id", "valid_until"),
        Index("ix_documents_other_content_hash", "content_hash"),
        Index("ix_documents_other_category", "category_id"),
    )
