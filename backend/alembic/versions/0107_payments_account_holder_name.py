"""Add account_holder_name to payment stage + committed payments.

Revision ID: 0107_payments_account_holder_name
Revises: 0106_payments_csv_account_payment_link
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0107_payments_account_holder_name"
down_revision: str | None = "0106_payments_csv_account_payment_link"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "payments_stage_items",
        sa.Column("account_holder_name", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "accounts_payments",
        sa.Column("account_holder_name", sa.String(length=255), nullable=True),
    )
    op.execute(
        """
        UPDATE payments_stage_items
        SET account_holder_name = NULLIF(TRIM(counterparty_name), '')
        WHERE account_holder_name IS NULL
        """
    )
    op.execute(
        """
        UPDATE accounts_payments
        SET account_holder_name = NULLIF(TRIM(counterparty_name), '')
        WHERE account_holder_name IS NULL
        """
    )


def downgrade() -> None:
    op.drop_column("accounts_payments", "account_holder_name")
    op.drop_column("payments_stage_items", "account_holder_name")
