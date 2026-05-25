"""Customer-provided timesheet entries (per workday)."""
from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import Date, Enum as SAEnum, ForeignKey, Index, Numeric, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import ReviewStatus, TimestampMixin, uuid_pk


class CustomerTimesheetEntry(Base, TimestampMixin):
    __tablename__ = "customer_timesheet_entries"

    id: Mapped[uuid.UUID] = uuid_pk()

    billing_run_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("billing_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
    )
    contractor_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("contractors.id", ondelete="SET NULL"),
        nullable=True,
    )
    site_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("construction_sites.id", ondelete="SET NULL"),
        nullable=True,
    )

    work_date: Mapped[date] = mapped_column(Date, nullable=False)
    hours: Mapped[float] = mapped_column(Numeric(6, 2), nullable=False)
    activity: Mapped[str | None] = mapped_column(String(255), nullable=True)

    source_document_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents_suscheine.id", ondelete="SET NULL"),
        nullable=True,
    )

    review_status: Mapped[str] = mapped_column(
        SAEnum(ReviewStatus, name="review_status", create_type=False),
        nullable=False,
        default=ReviewStatus.imported.value,
    )

    __table_args__ = (
        Index(
            "ix_customer_timesheet_entries_lookup",
            "billing_run_id",
            "contractor_id",
            "work_date",
        ),
    )
