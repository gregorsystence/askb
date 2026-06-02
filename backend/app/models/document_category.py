"""Standalone hierarchical document category taxonomy (adjacency list).

This taxonomy is intentionally decoupled: it has no foreign keys into any
document table. Document tables reference a category via ``category_id``; the
taxonomy itself never references documents. Hierarchy is modelled as an
adjacency list (``parent_id`` self-FK) with cached ``level`` and a materialized
``path`` for breadcrumb / subtree queries (WordPress-style category tree).
"""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, ForeignKey, Index, Integer, SmallInteger, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class DocumentCategory(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_categories"

    id: Mapped[uuid.UUID] = uuid_pk()
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents_categories.id", ondelete="RESTRICT"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(200), nullable=False)
    # 1 = root, 2 = child, 3 = grandchild ...
    level: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    # Materialized path of slugs, e.g. "projektdateien/baustelle/plaene".
    path: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (
        UniqueConstraint("parent_id", "slug", name="uq_documents_categories_parent_slug"),
        Index("ix_documents_categories_parent", "parent_id"),
        Index("ix_documents_categories_path", "path"),
        Index("ix_documents_categories_active", "is_active"),
    )
