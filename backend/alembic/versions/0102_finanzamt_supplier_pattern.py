"""Finanzamt master + supplier-style contacts.

Revision ID: 0102_finanzamt_supplier_pattern
Revises: 0101_finanzen_module
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0102_finanzamt_supplier_pattern"
down_revision: Union[str, Sequence[str], None] = "0101_finanzen_module"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "finanzamt",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("mandant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mandants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("name_normalized", sa.String(255), nullable=False),
        sa.Column("company", sa.String(255), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("phone", sa.String(64), nullable=True),
        sa.Column("mobile_phone", sa.String(64), nullable=True),
        sa.Column("fax_number", sa.String(64), nullable=True),
        sa.Column("street", sa.Text(), nullable=True),
        sa.Column("house_number", sa.String(32), nullable=True),
        sa.Column("postal_code", sa.String(32), nullable=True),
        sa.Column("city", sa.String(128), nullable=True),
        sa.Column("country", sa.String(128), nullable=True),
        sa.Column("file_reference", sa.String(128), nullable=True),
        sa.Column("tax_id", sa.String(64), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_finanzamt_mandant_id", "finanzamt", ["mandant_id"])
    op.create_index("ix_finanzamt_name_normalized", "finanzamt", ["name_normalized"])

    op.rename_table("finanzamt_contacts", "finanzamt_contacts_legacy")

    op.create_table(
        "finanzamt_contacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("finanzamt_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("finanzamt.id", ondelete="CASCADE"), nullable=False),
        sa.Column("first_name", sa.String(255), nullable=True),
        sa.Column("last_name", sa.String(255), nullable=False),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("phone", sa.String(64), nullable=True),
        sa.Column("position", sa.String(255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_finanzamt_contacts_finanzamt_id", "finanzamt_contacts", ["finanzamt_id"])
    op.create_index("ix_finanzamt_contacts_name", "finanzamt_contacts", ["last_name", "first_name"])

    op.execute(
        """
        INSERT INTO finanzamt (
            id, mandant_id, name, name_normalized, email, phone, file_reference, notes, status, created_at, updated_at
        )
        SELECT
            gen_random_uuid(),
            mandant_id,
            office_name,
            lower(regexp_replace(office_name, '[^a-zA-Z0-9]+', '_', 'g')),
            email,
            phone,
            file_reference,
            notes,
            'active',
            created_at,
            updated_at
        FROM finanzamt_contacts_legacy
        WHERE deleted_at IS NULL
        """
    )
    op.execute(
        """
        INSERT INTO finanzamt_contacts (
            id, finanzamt_id, first_name, last_name, email, phone, position, notes, active, created_at, updated_at
        )
        SELECT
            l.id,
            f.id,
            NULL,
            COALESCE(NULLIF(TRIM(l.clerk_name), ''), '—'),
            l.email,
            l.phone,
            NULL,
            l.notes,
            true,
            l.created_at,
            l.updated_at
        FROM finanzamt_contacts_legacy l
        JOIN finanzamt f ON f.mandant_id = l.mandant_id AND f.name = l.office_name
        WHERE l.deleted_at IS NULL
        """
    )

    op.drop_constraint("finanzamt_cases_contact_id_fkey", "finanzamt_cases", type_="foreignkey")
    op.create_foreign_key(
        "finanzamt_cases_contact_id_fkey",
        "finanzamt_cases",
        "finanzamt_contacts",
        ["contact_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.drop_table("finanzamt_contacts_legacy")


def downgrade() -> None:
    raise NotImplementedError("0102_finanzamt_supplier_pattern downgrade not supported")
