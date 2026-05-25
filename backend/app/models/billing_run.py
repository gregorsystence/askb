"""Billing run aggregates plus child tables."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Computed,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import (
    BillingFileRole,
    BillingResultCode,
    BillingRunStatus,
    SoftDeleteMixin,
    TimestampMixin,
    uuid_pk,
)


class BillingRun(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "billing_runs"

    id: Mapped[uuid.UUID] = uuid_pk()

    customer_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
    )

    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)

    status: Mapped[str] = mapped_column(
        SAEnum(
            BillingRunStatus,
            name="billing_run_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=BillingRunStatus.draft.value,
    )

    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invoice_generated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "customer_id",
            "period_start",
            "period_end",
            name="uq_billing_run_customer_period",
        ),
        Index("ix_billing_runs_customer_period", "customer_id", "period_start"),
    )


class BillingRunFile(Base, TimestampMixin):
    __tablename__ = "billing_run_files"

    id: Mapped[uuid.UUID] = uuid_pk()
    billing_run_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("billing_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents_suscheine.id", ondelete="RESTRICT"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(
        SAEnum(
            BillingFileRole,
            name="billing_file_role",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
    )


class BillingRunResult(Base, TimestampMixin):
    __tablename__ = "billing_run_results"

    id: Mapped[uuid.UUID] = uuid_pk()
    billing_run_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("billing_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    contractor_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("contractors.id", ondelete="RESTRICT"),
        nullable=False,
    )
    site_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("construction_sites.id", ondelete="SET NULL"),
        nullable=True,
    )

    work_date: Mapped[date] = mapped_column(Date, nullable=False)
    customer_hours: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)
    contractor_hours: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)

    diff: Mapped[float | None] = mapped_column(
        Numeric(6, 2),
        Computed("COALESCE(contractor_hours, 0) - COALESCE(customer_hours, 0)", persisted=True),
        nullable=True,
    )

    result_code: Mapped[str] = mapped_column(
        SAEnum(
            BillingResultCode,
            name="billing_result_code",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=BillingResultCode.ok.value,
    )

    notes: Mapped[str | None] = mapped_column(String(512), nullable=True)
