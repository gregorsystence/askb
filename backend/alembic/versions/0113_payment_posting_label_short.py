"""0113 — label_short for payment_posting_accounts select display."""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0113_payment_posting_label_short"
down_revision: Union[str, Sequence[str], None] = "0112_payment_posting_fa_patterns"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SHORT_LABELS: tuple[tuple[str, str], ...] = (
    ("1800", "Privatentnahme"),
    ("3123", "Sub §13b"),
    ("4673", "Reisekosten"),
    ("4810", "Reparatur"),
    ("8400", "Erlöse 19%"),
    ("1780", "USt FA"),
    ("1810", "ESt FA"),
    ("1571", "FA Erstattung"),
    ("1770", "Sonst. Steuern"),
)


def upgrade() -> None:
    op.add_column(
        "payment_posting_accounts",
        sa.Column("label_short", sa.String(length=64), nullable=True),
    )
    conn = op.get_bind()
    for account_number, label_short in _SHORT_LABELS:
        conn.execute(
            sa.text(
                """
                UPDATE payment_posting_accounts
                SET label_short = :label_short, updated_at = now()
                WHERE account_number = :account_number AND deleted_at IS NULL
                """
            ),
            {"account_number": account_number, "label_short": label_short},
        )


def downgrade() -> None:
    op.drop_column("payment_posting_accounts", "label_short")
