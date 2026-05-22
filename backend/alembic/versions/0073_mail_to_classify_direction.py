"""Add direction column to mail_to_classify (schema only; data via script).

Revision ID: 0073_mail_to_classify_direction
Revises: 0072_invoice_amount_canonical
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0073_mail_to_classify_direction"
down_revision: Union[str, Sequence[str], None] = "0072_invoice_amount_canonical"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "mail_to_classify",
        sa.Column("direction", sa.String(length=16), nullable=True),
    )
    op.create_index("ix_mail_to_classify_direction", "mail_to_classify", ["direction"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_mail_to_classify_direction", table_name="mail_to_classify")
    op.drop_column("mail_to_classify", "direction")
