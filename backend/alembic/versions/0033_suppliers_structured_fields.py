"""Add structured fields to suppliers.

Revision ID: 0033_suppliers_structured_fields
Revises: 0032_mandants_tables
Create Date: 2026-05-17
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0033_suppliers_structured_fields"
down_revision: Union[str, Sequence[str], None] = "0032_mandants_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("suppliers", sa.Column("first_name", sa.String(length=255), nullable=True))
    op.add_column("suppliers", sa.Column("phone", sa.String(length=64), nullable=True))
    op.add_column("suppliers", sa.Column("street", sa.Text(), nullable=True))
    op.add_column("suppliers", sa.Column("house_number", sa.String(length=32), nullable=True))
    op.add_column("suppliers", sa.Column("postal_code", sa.String(length=32), nullable=True))
    op.add_column("suppliers", sa.Column("city", sa.String(length=128), nullable=True))
    op.add_column("suppliers", sa.Column("country", sa.String(length=128), nullable=True))
    op.add_column("suppliers", sa.Column("tax_id", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("suppliers", "tax_id")
    op.drop_column("suppliers", "country")
    op.drop_column("suppliers", "city")
    op.drop_column("suppliers", "postal_code")
    op.drop_column("suppliers", "house_number")
    op.drop_column("suppliers", "street")
    op.drop_column("suppliers", "phone")
    op.drop_column("suppliers", "first_name")

