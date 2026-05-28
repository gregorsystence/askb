"""0121 — Buchungskonto 1890 Privateinlage."""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0121_payment_posting_privateinlage"
down_revision: Union[str, Sequence[str], None] = "0120_mandant_owner_names"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO payment_posting_accounts
            (account_number, label_de, label_short, description_de, direction, entity_kinds,
             is_top_match, priority, is_active, created_at, updated_at)
        SELECT '1890', 'Privateinlagen', 'Privateinlage',
               'Eingang vom Inhaber — Privateinlage im Verwendungszweck',
               'incoming', '["mandant", "other_contact"]'::jsonb,
               true, 295, true, now(), now()
        WHERE NOT EXISTS (
            SELECT 1 FROM payment_posting_accounts
            WHERE account_number = '1890' AND deleted_at IS NULL
        )
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE payment_posting_accounts
        SET deleted_at = now(), updated_at = now()
        WHERE account_number = '1890' AND deleted_at IS NULL
        """
    )
