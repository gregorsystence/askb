"""Add mandants and mandant_contacts tables.

Revision ID: 0032_mandants_tables
Revises: 0031_document_type_softdelete
Create Date: 2026-05-17
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0032_mandants_tables"
down_revision: Union[str, Sequence[str], None] = "0031_document_type_softdelete"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    entity_status = postgresql.ENUM("active", "inactive", "unconfirmed", name="entity_status", create_type=False)
    op.create_table(
        "mandants",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("company_name", sa.String(length=255), nullable=False),
        sa.Column("company_name_normalized", sa.String(length=255), nullable=False),
        sa.Column("street", sa.Text(), nullable=True),
        sa.Column("house_number", sa.String(length=32), nullable=True),
        sa.Column("postal_code", sa.String(length=32), nullable=True),
        sa.Column("city", sa.String(length=128), nullable=True),
        sa.Column("country", sa.String(length=128), nullable=False, server_default="Deutschland"),
        sa.Column(
            "status",
            entity_status,
            nullable=False,
            server_default="active",
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_mandants_company_name_normalized", "mandants", ["company_name_normalized"], unique=False)

    op.create_table(
        "mandant_contacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column(
            "mandant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mandants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("first_name", sa.String(length=255), nullable=True),
        sa.Column("last_name", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("phone", sa.String(length=64), nullable=True),
        sa.Column("position", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_mandant_contacts_mandant_id", "mandant_contacts", ["mandant_id"], unique=False)
    op.create_index("ix_mandant_contacts_email", "mandant_contacts", ["email"], unique=False)
    op.create_index("ix_mandant_contacts_name", "mandant_contacts", ["last_name", "first_name"], unique=False)

    op.alter_column("mandants", "country", server_default=None)
    op.alter_column("mandants", "status", server_default=None)
    op.alter_column("mandant_contacts", "active", server_default=None)


def downgrade() -> None:
    op.drop_index("ix_mandant_contacts_name", table_name="mandant_contacts")
    op.drop_index("ix_mandant_contacts_email", table_name="mandant_contacts")
    op.drop_index("ix_mandant_contacts_mandant_id", table_name="mandant_contacts")
    op.drop_table("mandant_contacts")
    op.drop_index("ix_mandants_company_name_normalized", table_name="mandants")
    op.drop_table("mandants")

