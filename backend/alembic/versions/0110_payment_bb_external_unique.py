"""Unique bb_external_id on active banking_account_payments (idempotent commit)."""
from __future__ import annotations

from alembic import op

revision: str = "0110_payment_bb_external_unique"
down_revision: str | None = "0109_rename_accounts_payments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_banking_account_payments_bb_external_active
        ON banking_account_payments (bb_external_id)
        WHERE deleted_at IS NULL AND bb_external_id IS NOT NULL
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_banking_account_payments_bb_external_active")
