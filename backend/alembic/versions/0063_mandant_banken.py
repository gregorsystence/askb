"""Migration: mandant_banken table.

Revision ID: 0063_mandant_banken
Revises: 0062_purchase_order_subunternehmer
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0063_mandant_banken"
down_revision: Union[str, None] = "0062_purchase_order_su"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "mandant_banken",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("bankname", sa.String(length=255), nullable=False),
        sa.Column("mandant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("mandant_firma", sa.String(length=255), nullable=True),
        sa.Column("blz", sa.String(length=32), nullable=True),
        sa.Column("iban", sa.String(length=64), nullable=True),
        sa.Column("kontonummer", sa.String(length=64), nullable=True),
        sa.Column("adresse", sa.Text(), nullable=True),
        sa.Column("bank_aktiv", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["mandant_id"], ["mandants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_mandant_banken_mandant_id", "mandant_banken", ["mandant_id"], unique=False)
    op.create_index("ix_mandant_banken_iban", "mandant_banken", ["iban"], unique=False)
    op.create_index("ix_mandant_banken_mandant_active", "mandant_banken", ["mandant_id", "bank_aktiv"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_mandant_banken_mandant_active", table_name="mandant_banken")
    op.drop_index("ix_mandant_banken_iban", table_name="mandant_banken")
    op.drop_index("ix_mandant_banken_mandant_id", table_name="mandant_banken")
    op.drop_table("mandant_banken")
