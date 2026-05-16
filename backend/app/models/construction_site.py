"""Construction site model (linked to a customer)."""
from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import Date, Enum as SAEnum, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import EntityStatus, SoftDeleteMixin, TimestampMixin, uuid_pk


class ConstructionSite(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "construction_sites"

    id: Mapped[uuid.UUID] = uuid_pk()

    customer_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    name_normalized: Mapped[str] = mapped_column(String(255), nullable=False)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    project_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(
        SAEnum(EntityStatus, name="entity_status", create_type=False),
        nullable=False,
        default=EntityStatus.active.value,
    )
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_construction_sites_name_normalized", "name_normalized"),
    )
