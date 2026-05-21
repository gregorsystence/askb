"""Storage path registry model."""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import TimestampMixin, uuid_pk


class StoragePath(Base, TimestampMixin):
    __tablename__ = "storage_paths"

    id: Mapped[uuid.UUID] = uuid_pk()
    logical_name: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    document_type_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sharepoint_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    local_path_template: Mapped[str] = mapped_column(Text, nullable=False)
    bucket: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
