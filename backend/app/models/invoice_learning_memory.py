"""Learning memory for recurring invoice layouts."""
from __future__ import annotations

import uuid

from sqlalchemy import Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class InvoiceLearningMemory(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "invoice_learning_memory"

    id: Mapped[uuid.UUID] = uuid_pk()
    sender_type: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    sender_reference_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    sender_email: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    text_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    structure_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source_kind: Mapped[str] = mapped_column(String(24), nullable=False, default="auto")
    confidence_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    accepted_fields: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    rejected_fields: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    corrected_fields: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "sender_type",
            "sender_reference_id",
            "text_fingerprint",
            name="uq_invoice_learning_memory_sender_fingerprint",
        ),
    )

