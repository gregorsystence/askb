"""Add company, mobile phone and fax number to suppliers.

Revision ID: 0037_supplier_contact_fields
Revises: 0036_invoice_policy_learning
Create Date: 2026-05-17
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0037_supplier_contact_fields"
down_revision: Union[str, Sequence[str], None] = "0036_invoice_policy_learning"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("suppliers", sa.Column("company", sa.String(length=255), nullable=True))
    op.add_column("suppliers", sa.Column("mobile_phone", sa.String(length=64), nullable=True))
    op.add_column("suppliers", sa.Column("fax_number", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("suppliers", "fax_number")
    op.drop_column("suppliers", "mobile_phone")
    op.drop_column("suppliers", "company")
