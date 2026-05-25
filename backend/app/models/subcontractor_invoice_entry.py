"""Subcontractor invoice line entries extracted from invoices."""
from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import (
    CHAR,
    Date,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Numeric,
    String,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import MatchStatus, ReviewStatus, TimestampMixin, uuid_pk


class SubcontractorInvoiceEntry(Base, TimestampMixin):
    __tablename__ = "subcontractor_invoice_entries"

    id: Mapped[uuid.UUID] = uuid_pk()

    billing_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("billing_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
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

    invoice_no: Mapped[str | None] = mapped_column(String(128), nullable=True)
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    work_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    hours: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)
    hourly_rate: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)
    line_amount: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False, default="EUR")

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
    match_status: Mapped[str] = mapped_column(
        SAEnum(MatchStatus, name="match_status", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=MatchStatus.suggested.value,
    )

    __table_args__ = (
        Index(
            "ix_subcontractor_invoice_entries_lookup",
            "billing_run_id",
            "contractor_id",
            "work_date",
        ),
    )
