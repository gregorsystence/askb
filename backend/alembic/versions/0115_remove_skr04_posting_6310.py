"""0115 — remove SKR04 posting account 6310 from active SKR03 list."""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0115_remove_skr04_posting_6310"
down_revision: Union[str, Sequence[str], None] = "0114_payment_posting_rent_miete"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            UPDATE payment_posting_accounts
            SET deleted_at = now(), updated_at = now(), is_active = false
            WHERE account_number = '6310' AND deleted_at IS NULL
            """
        )
    )


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            UPDATE payment_posting_accounts
            SET deleted_at = NULL, updated_at = now(), is_active = true
            WHERE account_number = '6310'
            """
        )
    )
