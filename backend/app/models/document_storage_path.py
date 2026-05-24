"""Registry of local and SharePoint storage locations per document type."""
from __future__ import annotations

import uuid

from sqlalchemy import String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import TimestampMixin, uuid_pk


class DocumentStoragePath(Base, TimestampMixin):
    __tablename__ = "document_storage_paths"
    __table_args__ = (UniqueConstraint("ort", name="uq_document_storage_paths_ort"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    ort: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    document_type: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    local_path: Mapped[str] = mapped_column(Text, nullable=False)
    sharepoint_url: Mapped[str | None] = mapped_column(Text, nullable=True)
