"""Add gen_random_uuid default to banking_accounts.id.

Revision ID: 0108_banking_accounts_id_default
Revises: 0107_payments_account_holder_name
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0108_banking_accounts_id_default"
down_revision: str | None = "0107_payments_account_holder_name"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "banking_accounts",
        "id",
        server_default=sa.text("gen_random_uuid()"),
        existing_type=sa.UUID(),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "banking_accounts",
        "id",
        server_default=None,
        existing_type=sa.UUID(),
        existing_nullable=False,
    )
