"""Standalone document keyword vocabulary (flat, WordPress-tag style).

Decoupled vocabulary used for autocomplete and search. Documents store their
keywords as an array of slugs on the document row; this table is only the
canonical vocabulary (display name + normalized slug + usage counter). No
foreign keys into document tables.
"""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class DocumentKeyword(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_keywords"

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    usage_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (
        Index("ix_documents_keywords_slug", "slug"),
        Index("ix_documents_keywords_active", "is_active"),
    )
