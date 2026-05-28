"""0125 — SKR03 8337 Erlöse §13b für Kundeneingänge."""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0125_payment_posting_erloese_13b"
down_revision: Union[str, Sequence[str], None] = "0124_payment_posting_versicherung"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ERLOESE_13B_PATTERNS = [
    {
        "field": "purpose",
        "pattern": r"§\s*13\s*b|13b\s*ustg|steuerschuldnerschaft|reverse\s*charge|tax\s*exchange",
        "weight": 90,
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
                   CAST(:entity_kinds AS jsonb), CAST(:purpose_patterns AS jsonb),
                   :is_top_match, :priority, true, now(), now()
            WHERE NOT EXISTS (
                SELECT 1 FROM payment_posting_accounts
                WHERE account_number = CAST(:account_number AS varchar) AND deleted_at IS NULL
            )
            """
        ),
        {
            "account_number": "8337",
            "label_de": "Erlöse aus Leistungen, für die der Leistungsempfänger die Umsatzsteuer nach § 13b UStG schuldet",
            "label_short": "Erlöse §13b",
            "description_de": "SKR03 — Kundeneingänge mit Steuerschuldnerschaft / tax_exchange (Reverse Charge)",
            "direction": "incoming",
            "entity_kinds": json.dumps(["kunde"]),
            "purpose_patterns": json.dumps(_ERLOESE_13B_PATTERNS),
            "is_top_match": True,
            "priority": 285,
        },
    )
    conn.execute(
        sa.text(
            """
            UPDATE payment_posting_accounts
            SET description_de = 'SKR03 — Erlöse 19% USt (Kundeneingänge mit ausgewiesener USt)',
                updated_at = now()
            WHERE account_number = '8400' AND deleted_at IS NULL
            """
        ),
    )


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            UPDATE payment_posting_accounts
            SET deleted_at = now(), updated_at = now()
            WHERE account_number = '8337' AND deleted_at IS NULL
            """
        ),
    )
