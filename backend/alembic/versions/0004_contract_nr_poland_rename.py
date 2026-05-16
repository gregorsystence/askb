"""Rename contractor contract PL column to contractor_contract_nr_poland.

Revision ID: 0004_contract_nr_poland_rename
Revises: 0003_contractor_norm_start
Create Date: 2026-05-13
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op


revision: str = "0004_contract_nr_poland_rename"
down_revision: Union[str, Sequence[str], None] = "0003_contractor_norm_start"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "contractors",
        "contractor_contract_number_pl",
        new_column_name="contractor_contract_nr_poland",
    )
    op.alter_column(
        "contractors",
        "contractor_contract_number_pl_normalized",
        new_column_name="contractor_contract_nr_poland_normalized",
    )


def downgrade() -> None:
    op.alter_column(
        "contractors",
        "contractor_contract_nr_poland_normalized",
        new_column_name="contractor_contract_number_pl_normalized",
    )
    op.alter_column(
        "contractors",
        "contractor_contract_nr_poland",
        new_column_name="contractor_contract_number_pl",
    )
