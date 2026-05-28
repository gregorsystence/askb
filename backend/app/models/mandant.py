"""Mandant master data model (firm data only)."""
from __future__ import annotations

import uuid

from sqlalchemy import Enum as SAEnum, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import EntityStatus, SoftDeleteMixin, TimestampMixin, uuid_pk


class Mandant(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "mandants"

    id: Mapped[uuid.UUID] = uuid_pk()

    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    company_name_normalized: Mapped[str] = mapped_column(String(255), nullable=False)
    street: Mapped[str | None] = mapped_column(Text, nullable=True)
    house_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    country: Mapped[str] = mapped_column(String(128), nullable=False, default="Deutschland")
    status: Mapped[str] = mapped_column(
        SAEnum(EntityStatus, name="entity_status", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=EntityStatus.active.value,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    email_domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    owner_first_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    owner_last_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    __table_args__ = (Index("ix_mandants_company_name_normalized", "company_name_normalized"),)

