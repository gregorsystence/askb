"""Add mandatory expiry_date to contractor document requirements.

Revision ID: 0007_req_expiry_date
Revises: 0006_add_contractor_area
Create Date: 2026-05-13
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0007_req_expiry_date"
down_revision: Union[str, Sequence[str], None] = "0006_add_contractor_area"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "contractor_document_requirements",
        sa.Column("expiry_date", sa.Date(), nullable=True),
    )
    op.execute(
        "UPDATE contractor_document_requirements "
        "SET expiry_date = CURRENT_DATE "
        "WHERE expiry_date IS NULL"
    )
    op.alter_column(
        "contractor_document_requirements",
        "expiry_date",
        existing_type=sa.Date(),
        nullable=False,
    )


def downgrade() -> None:
    op.drop_column("contractor_document_requirements", "expiry_date")
