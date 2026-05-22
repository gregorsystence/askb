"""Add kundennummer to suppliers.

Revision ID: 0080_suppliers_kundennummer
Revises: 0079_emailteam_invoice_correction
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0080_suppliers_kundennummer"
down_revision: Union[str, Sequence[str], None] = "0079_emailteam_invoice_correction"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("suppliers", sa.Column("kundennummer", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("suppliers", "kundennummer")
