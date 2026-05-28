"""0122 — own_bank_account_id on payment stage + committed rows."""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0122_payment_own_house_bank"
down_revision: Union[str, Sequence[str], None] = "0121_payment_posting_privateinlage"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "payments_stage_items",
        sa.Column(
            "own_bank_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("banking_accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_payments_stage_items_own_bank_account_id",
        "payments_stage_items",
        ["own_bank_account_id"],
    )
    op.add_column(
        "banking_account_payments",
        sa.Column(
            "own_bank_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("banking_accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_banking_account_payments_own_bank_account_id",
        "banking_account_payments",
        ["own_bank_account_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_banking_account_payments_own_bank_account_id", table_name="banking_account_payments")
    op.drop_column("banking_account_payments", "own_bank_account_id")
    op.drop_index("ix_payments_stage_items_own_bank_account_id", table_name="payments_stage_items")
    op.drop_column("payments_stage_items", "own_bank_account_id")
