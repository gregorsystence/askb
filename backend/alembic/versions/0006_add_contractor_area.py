"""Add contractor_area text field to contractors.

Revision ID: 0006_add_contractor_area
Revises: 0005_drop_contract_norm_cols
Create Date: 2026-05-13
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0006_add_contractor_area"
down_revision: Union[str, Sequence[str], None] = "0005_drop_contract_norm_cols"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("contractors", sa.Column("contractor_area", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("contractors", "contractor_area")
