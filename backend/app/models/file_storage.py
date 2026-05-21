"""File storage tracking model."""
from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import uuid_pk


class FileStorage(Base):
    __tablename__ = "file_storage"

    id: Mapped[uuid.UUID] = uuid_pk()
    original_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    storage_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    local_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    sharepoint_item_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    storage_path_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("storage_paths.id", ondelete="SET NULL"),
        nullable=True,
    )
    document_type_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
