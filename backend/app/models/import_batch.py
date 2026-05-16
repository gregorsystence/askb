"""Import batches and import items (System B inbox)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import (
    ImportBatchStatus,
    ImportKind,
    ReviewStatus,
    TimestampMixin,
    uuid_pk,
)


class ImportBatch(Base, TimestampMixin):
    __tablename__ = "import_batches"

    id: Mapped[uuid.UUID] = uuid_pk()
    kind: Mapped[str] = mapped_column(
        SAEnum(ImportKind, name="import_kind", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )
    source_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(
        SAEnum(
            ImportBatchStatus,
            name="import_batch_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=ImportBatchStatus.pending.value,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class ImportItem(Base, TimestampMixin):
    __tablename__ = "import_items"

    id: Mapped[uuid.UUID] = uuid_pk()
    batch_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("import_batches.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    raw_payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    extracted: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    target_entity: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    review_status: Mapped[str] = mapped_column(
        SAEnum(ReviewStatus, name="review_status", create_type=False),
        nullable=False,
        default=ReviewStatus.imported.value,
    )
    conflict_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
