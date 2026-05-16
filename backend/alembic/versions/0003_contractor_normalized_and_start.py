"""Add contractor contract normalized fields and contractor_sstart date.

Revision ID: 0003_contractor_norm_start
Revises: 0002_contractors_prefixed_fields
Create Date: 2026-05-13
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0003_contractor_norm_start"
down_revision: Union[str, Sequence[str], None] = "0002_contractors_prefixed_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "contractors",
        sa.Column("contractor_contract_nr_germany_normalized", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "contractors",
        sa.Column("contractor_contract_number_pl_normalized", sa.String(length=64), nullable=True),
    )
    op.add_column("contractors", sa.Column("contractor_sstart", sa.Date(), nullable=True))

    # Normalize existing contract numbers: lowercase and keep only a-z/0-9.
    op.execute(
        """
        UPDATE contractors
        SET contractor_contract_nr_germany_normalized =
            NULLIF(regexp_replace(lower(coalesce(contractor_contract_nr_germany, '')), '[^a-z0-9]', '', 'g'), '')
        """
    )
    op.execute(
        """
        UPDATE contractors
        SET contractor_contract_number_pl_normalized =
            NULLIF(regexp_replace(lower(coalesce(contractor_contract_number_pl, '')), '[^a-z0-9]', '', 'g'), '')
        """
    )


def downgrade() -> None:
    op.drop_column("contractors", "contractor_sstart")
    op.drop_column("contractors", "contractor_contract_number_pl_normalized")
    op.drop_column("contractors", "contractor_contract_nr_germany_normalized")
