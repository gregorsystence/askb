"""DB-backed sender email/domain patterns for entity identity matching."""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class EntityEmailMatchPattern(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "entity_email_match_patterns"

    id: Mapped[uuid.UUID] = uuid_pk()
    entity_kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    entity_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    pattern: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    match_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="domain_suffix")
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False, default="identity_email_pattern_match")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_entity_email_match_patterns_entity_active", "entity_kind", "entity_id", "active"),
    )
