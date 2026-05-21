"""Customer-specific document proofs (parallel to documents for SU scheine)."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import BigInteger, Date, Enum as SAEnum, ForeignKey, Index, Integer, String, Text, DateTime
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import DocumentSource, DocumentStatus, ReviewStatus, SoftDeleteMixin, TimestampMixin, uuid_pk


class DocumentCustomer(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_customer"

    id: Mapped[uuid.UUID] = uuid_pk()
    storage_data_table: Mapped[str] = mapped_column(String(64), nullable=False, default="documents_customer", index=True)

    document_type_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_types.id", ondelete="RESTRICT"),
        nullable=False,
    )
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("customers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    customer_contact_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("customer_contacts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    mandant_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)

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
        default=DocumentSource.email.value,
    )

    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    reference_no: Mapped[str | None] = mapped_column(String(128), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    ocr_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    translation_text_de: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[str] = mapped_column(
        SAEnum(DocumentStatus, name="document_status", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=DocumentStatus.assigned.value,
    )
    review_status: Mapped[str] = mapped_column(
        SAEnum(ReviewStatus, name="review_status", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=ReviewStatus.classified.value,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_stage_item_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)

    __table_args__ = (
        Index("ix_documents_customer_type_expiry", "document_type_id", "valid_until"),
        Index("ix_documents_customer_customer_type", "customer_id", "document_type_id"),
    )
