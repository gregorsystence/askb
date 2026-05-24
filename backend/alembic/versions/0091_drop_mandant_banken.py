"""Drop legacy mandant_banken after banking_accounts migration (B1-03)."""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0091_drop_mandant_banken"
down_revision: Union[str, Sequence[str], None] = "0090_heuristic_parity_seeds"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    has_legacy = conn.execute(
        sa.text(
            "SELECT 1 FROM information_schema.tables WHERE table_name = 'mandant_banken'"
        )
    ).scalar()
    if not has_legacy:
        return
    op.drop_table("mandant_banken")


def downgrade() -> None:
    op.create_table(
        "mandant_banken",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("mandant_id", sa.UUID(), nullable=False),
        sa.Column("bankname", sa.String(length=255), nullable=False),
        sa.Column("blz", sa.String(length=32), nullable=True),
        sa.Column("iban", sa.String(length=64), nullable=True),
        sa.Column("kontonummer", sa.String(length=64), nullable=True),
        sa.Column("adresse", sa.Text(), nullable=True),
        sa.Column("bank_aktiv", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("mandant_firma", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
