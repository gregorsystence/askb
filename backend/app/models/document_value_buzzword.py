"""Configurable buzzwords/synonyms for deterministic field extraction."""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class DocumentValueBuzzword(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "document_value_buzzwords"

    id: Mapped[uuid.UUID] = uuid_pk()
    field_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    locale: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    pattern: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    is_regex: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)

    __table_args__ = (
        Index("ix_doc_value_buzzwords_field_active", "field_key", "is_active"),
    )
