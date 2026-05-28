"""0124 — SKR03 4360 Versicherungen + Erkennungsmuster."""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0124_payment_posting_versicherung"
down_revision: Union[str, Sequence[str], None] = "0123_payment_posting_mopla_dticket"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_VERSICHERUNG_PATTERNS = [
    {
        "field": "counterparty",
        "pattern": (
            r"versicherung|versicherungs\s*ag|\bvhv\b|allianz|hdi|ergo|axa|debeka|generali|"
            r"devk|cosmos|lvm|vkb|signal\s+iduna|barmenia|inter\s*hallesche|württembergische|"
            r"r\+v|r\s*&\s*v|hannoversche|gothaer|conti|uniqa"
        ),
        "weight": 92,
    },
    {
        "field": "purpose",
        "pattern": (
            r"versicherung|versicherungsbeitrag|pr[aä]mie|haftpflicht|betriebshaftpflicht|"
            r"rechtsschutz|inventar|inhaltsversicherung|gebäudeversicherung"
        ),
        "weight": 85,
    },
    {
        "field": "any",
        "pattern": r"versicherung|versicherungsbeitrag|haftpflicht",
        "weight": 80,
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
            "account_number": "4360",
            "label_de": "Versicherungen",
            "label_short": "Versicherung",
            "description_de": "SKR03 — betriebliche Versicherungsprämien (Haftpflicht, Rechtsschutz, Inventar, …)",
            "direction": "outgoing",
            "purpose_patterns": json.dumps(_VERSICHERUNG_PATTERNS),
            "is_top_match": True,
            "priority": 230,
        },
    )


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            UPDATE payment_posting_accounts
            SET deleted_at = now(), updated_at = now()
            WHERE account_number = '4360' AND deleted_at IS NULL
            """
        ),
    )
