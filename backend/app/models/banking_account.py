"""Unified banking accounts for all entity kinds."""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, Index, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class BankingAccount(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "banking_accounts"

    id: Mapped[uuid.UUID] = uuid_pk()
    owner_kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    blz: Mapped[str | None] = mapped_column(String(32), nullable=True)
    iban: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    bic: Mapped[str | None] = mapped_column(String(16), nullable=True)
    bankname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    account_holder_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (
        Index("ix_banking_accounts_owner", "owner_kind", "owner_id"),
    )
