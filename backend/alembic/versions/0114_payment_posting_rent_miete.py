"""0114 — Miete Buchungskonten SKR03 4210 / SKR04 6310 + HIH Vermieter."""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0114_payment_posting_rent_miete"
down_revision: Union[str, Sequence[str], None] = "0113_payment_posting_label_short"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_HIH_PATTERNS = [
    {
        "field": "iban",
        "pattern": r"DE75550104001035534849",
        "weight": 98,
    },
    {
        "field": "counterparty",
        "pattern": r"hih\s+sv|deutschland\s+wohnen|wohnen\s+invest",
        "weight": 92,
    },
    {
        "field": "purpose",
        "pattern": r"miete|mieternummer|nutzungsentgelt|kaltmiete|warmmiete|wg\s+\d",
        "weight": 55,
    },
]

_RENT_SEEDS: tuple[tuple[str, str, str, str, str, bool, int, list[dict]], ...] = (
    (
        "4210",
        "Miete / unbewegliche Wirtschaftsgüter",
        "Miete",
        "SKR03 — Miete unbewegliche Wirtschaftsgüter (Ausgang)",
        "outgoing",
        True,
        260,
        _HIH_PATTERNS,
    ),
    (
        "6310",
        "Miete / unbewegliche Wirtschaftsgüter",
        "Miete SKR04",
        "SKR04 — Miete unbewegliche Wirtschaftsgüter (Referenz / manuell)",
        "outgoing",
        False,
        90,
        _HIH_PATTERNS,
    ),
)


def upgrade() -> None:
    conn = op.get_bind()
    for (
        account_number,
        label_de,
        label_short,
        description_de,
        direction,
        is_top_match,
        priority,
        patterns,
    ) in _RENT_SEEDS:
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
                "account_number": account_number,
                "label_de": label_de,
                "label_short": label_short,
                "description_de": description_de,
                "direction": direction,
                "purpose_patterns": json.dumps(patterns),
                "is_top_match": is_top_match,
                "priority": priority,
            },
        )


def downgrade() -> None:
    conn = op.get_bind()
    for account_number, *_ in _RENT_SEEDS:
        conn.execute(
            sa.text(
                """
                UPDATE payment_posting_accounts
                SET deleted_at = now(), updated_at = now()
                WHERE account_number = :account_number AND deleted_at IS NULL
                """
            ),
            {"account_number": account_number},
        )
