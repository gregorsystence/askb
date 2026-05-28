"""0123 — purpose_patterns for 4673 Reisekosten (MoPla / Deutschlandticket)."""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0123_payment_posting_mopla_dticket"
down_revision: Union[str, Sequence[str], None] = "0122_payment_own_house_bank"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_REISEKOSTEN_PATTERNS = [
    {
        "field": "counterparty",
        "pattern": r"MO\.?PLA|D-TICKET|Deutschland\s*ticket",
        "weight": 95,
    },
    {
        "field": "any",
        "pattern": r"MO\.?PLA.*D-TICKET|Deutschland\s*ticket",
        "weight": 90,
    },
]


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            UPDATE payment_posting_accounts
            SET purpose_patterns = CAST(:purpose_patterns AS jsonb),
                is_top_match = true,
                priority = GREATEST(COALESCE(priority, 0), 220),
                updated_at = now()
            WHERE account_number = '4673' AND deleted_at IS NULL
            """
        ),
        {"purpose_patterns": json.dumps(_REISEKOSTEN_PATTERNS)},
    )


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            UPDATE payment_posting_accounts
            SET purpose_patterns = NULL,
                is_top_match = false,
                priority = 120,
                updated_at = now()
            WHERE account_number = '4673' AND deleted_at IS NULL
            """
        ),
    )
