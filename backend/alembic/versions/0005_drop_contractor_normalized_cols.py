"""Drop accidental contractor normalized contract columns.

Revision ID: 0005_drop_contract_norm_cols
Revises: 0004_contract_nr_poland_rename
Create Date: 2026-05-13
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0005_drop_contract_norm_cols"
down_revision: Union[str, Sequence[str], None] = "0004_contract_nr_poland_rename"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_column("contractors", "contractor_contract_nr_poland_normalized")
    op.drop_column("contractors", "contractor_contract_nr_germany_normalized")


def downgrade() -> None:
    op.add_column(
        "contractors",
        sa.Column("contractor_contract_nr_germany_normalized", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "contractors",
        sa.Column("contractor_contract_nr_poland_normalized", sa.String(length=64), nullable=True),
    )
