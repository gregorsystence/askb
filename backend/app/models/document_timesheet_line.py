"""Per-day timesheet line rows extracted from subcontractor timesheets."""
from __future__ import annotations

import uuid
from datetime import date, time
from decimal import Decimal

from sqlalchemy import Date, ForeignKey, Index, Integer, Numeric, String, Text, Time
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class DocumentTimesheetLine(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "documents_timesheet_lines"

    id: Mapped[uuid.UUID] = uuid_pk()
    timesheet_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents_timesheets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    subunternehmer_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    subunternehmer_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    datum: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    baustelle: Mapped[str | None] = mapped_column(String(255), nullable=True)
    kommt_zeit: Mapped[time | None] = mapped_column(Time, nullable=True)
    geht_zeit: Mapped[time | None] = mapped_column(Time, nullable=True)
    abzug_pause: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    stunden_arbeitszeit: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    extraction_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_documents_timesheet_lines_timesheet_line", "timesheet_id", "line_no"),
    )
