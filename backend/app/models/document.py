"""Document types and uploaded documents."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    DateTime,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import (
    DocumentSource,
    DocumentStatus,
    DocumentTypeCode,
    OwnerKind,
    ReviewStatus,
    SoftDeleteMixin,
    TimestampMixin,
    uuid_pk,
)


class DocumentType(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "document_types"

    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(
        SAEnum(
            DocumentTypeCode,
            name="document_type_code",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        unique=True,
    )
    label_de: Mapped[str] = mapped_column(String(128), nullable=False)
    file_format: Mapped[str] = mapped_column(String(16), nullable=False, default="PDF")
    storage_target_table: Mapped[str | None] = mapped_column(String(64), nullable=True)
    storage_data_table: Mapped[str | None] = mapped_column(String(64), nullable=True)
    has_expiry: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_mandatory_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allowed_entity_kinds: Mapped[list[str] | None] = mapped_column(ARRAY(String(64)), nullable=True)


class Document(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_suscheine"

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
        SAEnum(
            DocumentSource,
            name="document_source",
            values_callable=lambda e: [m.value for m in e],
        ),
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

    document_group_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), nullable=True
    )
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
        SAEnum(
            DocumentStatus,
            name="document_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=DocumentStatus.uploaded.value,
    )
    review_status: Mapped[str] = mapped_column(
        SAEnum(
            ReviewStatus,
            name="review_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=ReviewStatus.imported.value,
    )

    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_documents_owner", "owner_kind", "owner_id"),
        Index("ix_documents_type_expiry", "document_type_id", "valid_until"),
        Index("ix_documents_content_hash", "content_hash"),
        Index("ix_documents_sharepoint_item_id", "sharepoint_item_id"),
        Index("ix_documents_sp_copy_status", "sharepoint_copy_status"),
        Index("ix_documents_group", "document_group_id"),
    )
