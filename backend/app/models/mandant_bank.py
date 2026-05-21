"""Mandant bank account master data."""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class MandantBank(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "mandant_banken"

    id: Mapped[uuid.UUID] = uuid_pk()
    bankname: Mapped[str] = mapped_column(String(255), nullable=False)
    mandant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("mandants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    mandant_firma: Mapped[str | None] = mapped_column(String(255), nullable=True)
    blz: Mapped[str | None] = mapped_column(String(32), nullable=True)
    iban: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    kontonummer: Mapped[str | None] = mapped_column(String(64), nullable=True)
    adresse: Mapped[str | None] = mapped_column(Text, nullable=True)
    bank_aktiv: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (
        Index("ix_mandant_banken_mandant_active", "mandant_id", "bank_aktiv"),
    )
