"""0117 — SKR03 0640 Darlehen / N26 Kreditrate matching."""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0117_payment_posting_darlehen_n26"
down_revision: Union[str, Sequence[str], None] = "0116_payment_posting_buero_bottcher"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_N26_CREDIT_PATTERNS = [
    {
        "field": "purpose",
        "pattern": r"consumer\s+credit\s+repayment|rückzahlung\s+des\s+n26\s+kredit|kreditrückzahlung|kreditrate",
        "weight": 96,
    },
    {
        "field": "counterparty",
        "pattern": r"n26\s+bank|n26\s+kredit",
        "weight": 92,
    },
    {
        "field": "purpose",
        "pattern": r"kredit|credit|repayment|rückzahlung",
        "weight": 55,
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
            "account_number": "0640",
            "label_de": "Darlehen (Kreditrate / Tilgung)",
            "label_short": "Kreditrate",
            "description_de": "SKR03 — Darlehen Tilgung (z. B. N26 Consumer Credit repayment)",
            "direction": "outgoing",
            "purpose_patterns": json.dumps(_N26_CREDIT_PATTERNS),
            "is_top_match": True,
            "priority": 258,
        },
    )


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            UPDATE payment_posting_accounts
            SET deleted_at = now(), updated_at = now(), is_active = false
            WHERE account_number = '0640' AND deleted_at IS NULL
            """
        )
    )
