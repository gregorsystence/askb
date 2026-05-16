"""Review tasks (control center for unverified imports/matches)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Numeric, String
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import (
    ReviewTaskKind,
    ReviewTaskStatus,
    TimestampMixin,
    uuid_pk,
)


class ReviewTask(Base, TimestampMixin):
    __tablename__ = "review_tasks"

    id: Mapped[uuid.UUID] = uuid_pk()
    kind: Mapped[str] = mapped_column(
        SAEnum(
            ReviewTaskKind,
            name="review_task_kind",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
    )
    related_kind: Mapped[str | None] = mapped_column(String(64), nullable=True)
    related_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        SAEnum(
            ReviewTaskStatus,
            name="review_task_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=ReviewTaskStatus.open.value,
    )
    confidence: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
