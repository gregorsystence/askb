"""Matching-only contact sink — not shown in CRM admin UI."""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class OtherContact(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "other_contacts"

    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    firma: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contact_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    entity_kind_hint: Mapped[str | None] = mapped_column(String(32), nullable=True)
    contact_match_kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (
        Index("ix_other_contacts_email", "email"),
        Index("ix_other_contacts_email_lower", "email"),
    )
