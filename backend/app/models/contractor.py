"""Contractor (Subunternehmer) master model."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import Boolean, Date, ForeignKey, Index, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._base import SoftDeleteMixin, TimestampMixin, uuid_pk


class Contractor(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "contractors"

    id: Mapped[uuid.UUID] = uuid_pk()
    contractor_name: Mapped[str] = mapped_column(String(255), nullable=False)
    contractor_first_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contractor_name_normalized: Mapped[str] = mapped_column(String(255), nullable=False)
    contractor_company: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contractor_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contractor_email_alt_1: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contractor_email_alt_2: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contractor_phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    contractor_street: Mapped[str | None] = mapped_column(Text, nullable=True)
    contractor_house_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    contractor_postal_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    contractor_city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    contractor_country: Mapped[str | None] = mapped_column(String(128), nullable=True)
    contractor_area: Mapped[str | None] = mapped_column(Text, nullable=True)
    contractor_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    contractor_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    contractor_default_hourly_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    contractor_contract_nr_germany: Mapped[str | None] = mapped_column(String(64), nullable=True)
    contractor_contract_nr_poland: Mapped[str | None] = mapped_column(String(64), nullable=True)
    contractor_sstart: Mapped[date | None] = mapped_column(Date, nullable=True)
    contractor_tax_id_pl_nip: Mapped[str | None] = mapped_column(String(32), nullable=True)
    contractor_photo_path: Mapped[str | None] = mapped_column(String(512), nullable=True)

    __table_args__ = (Index("ix_contractors_contractor_name_normalized", "contractor_name_normalized"),)


class ContractorDocumentRequirement(Base, TimestampMixin):
    __tablename__ = "contractor_document_requirements"

    id: Mapped[uuid.UUID] = uuid_pk()
    contractor_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("contractors.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_type_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_types.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    is_mandatory: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "contractor_id",
            "document_type_id",
            name="uq_contractor_document_requirements",
        ),
    )
