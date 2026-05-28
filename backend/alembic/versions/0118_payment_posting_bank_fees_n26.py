"""0118 — SKR03 4970 Bankgebühren + N26 Metal Mitgliedschaft."""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0118_payment_posting_bank_fees_n26"
down_revision: Union[str, Sequence[str], None] = "0117_payment_posting_darlehen_n26"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_N26_BANK_FEE_PATTERNS = [
    {
        "field": "purpose",
        "pattern": r"n26\s+metal\s+mitgliedschaft|metal\s+mitgliedschaft",
        "weight": 98,
    },
    {
        "field": "purpose",
        "pattern": r"dispokredit|zul[aä]ssiger\s+dispokredit",
        "weight": 88,
    },
    {
        "field": "counterparty",
        "pattern": r"^n26$|n26\s+bank",
        "weight": 82,
    },
]


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            INSERT INTO payment_posting_accounts
                (account_number, label_de, label_short, description_de, direction,
                 entity_kinds, purpose_patterns, is_top_match, priority, is_active,
                 created_at, updated_at)
            SELECT :account_number, :label_de, :label_short, :description_de, :direction,
                   NULL, CAST(:purpose_patterns AS jsonb),
                   :is_top_match, :priority, true, now(), now()
            WHERE NOT EXISTS (
                SELECT 1 FROM payment_posting_accounts
                WHERE account_number = CAST(:account_number AS varchar) AND deleted_at IS NULL
            )
            """
        ),
        {
            "account_number": "4970",
            "label_de": "Nebenkosten des Geldverkehrs / Bankgebühren",
            "label_short": "Bankgebühren",
            "description_de": "SKR03 — Bankgebühren (z. B. N26 Metal Mitgliedschaft, Dispo)",
            "direction": "outgoing",
            "purpose_patterns": json.dumps(_N26_BANK_FEE_PATTERNS),
            "is_top_match": True,
            "priority": 252,
        },
    )


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            UPDATE payment_posting_accounts
            SET deleted_at = now(), updated_at = now(), is_active = false
            WHERE account_number = '4970' AND deleted_at IS NULL
            """
        )
    )
