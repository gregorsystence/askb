"""0126 — extend 4673 purpose_patterns for MOPLA BEWEGT."""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0126_payment_posting_mopla_bewegt"
down_revision: Union[str, Sequence[str], None] = "0125_payment_posting_erloese_13b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_EXTRA_PATTERNS = [
    {
        "field": "counterparty",
        "pattern": r"MOPLA\s*BEWEGT",
        "weight": 92,
    },
    {
        "field": "any",
        "pattern": r"MOPLA\s*BEWEGT",
        "weight": 88,
    },
]


def upgrade() -> None:
    conn = op.get_bind()
    row = conn.execute(
        sa.text(
            """
            SELECT purpose_patterns
            FROM payment_posting_accounts
            WHERE account_number = '4673' AND deleted_at IS NULL
            LIMIT 1
            """
        )
    ).fetchone()
    existing = list(row[0] or []) if row else []
    merged = list(existing)
    seen = {json.dumps(p, sort_keys=True) for p in existing if isinstance(p, dict)}
    for entry in _EXTRA_PATTERNS:
        key = json.dumps(entry, sort_keys=True)
        if key not in seen:
            merged.append(entry)
            seen.add(key)
    conn.execute(
        sa.text(
            """
            UPDATE payment_posting_accounts
            SET purpose_patterns = CAST(:purpose_patterns AS jsonb),
                updated_at = now()
            WHERE account_number = '4673' AND deleted_at IS NULL
            """
        ),
        {"purpose_patterns": json.dumps(merged)},
    )


def downgrade() -> None:
    conn = op.get_bind()
    row = conn.execute(
        sa.text(
            """
            SELECT purpose_patterns
            FROM payment_posting_accounts
            WHERE account_number = '4673' AND deleted_at IS NULL
            LIMIT 1
            """
        )
    ).fetchone()
    if not row:
        return
    existing = [p for p in (row[0] or []) if isinstance(p, dict)]
    remove_keys = {json.dumps(p, sort_keys=True) for p in _EXTRA_PATTERNS}
    filtered = [p for p in existing if json.dumps(p, sort_keys=True) not in remove_keys]
    conn.execute(
        sa.text(
            """
            UPDATE payment_posting_accounts
            SET purpose_patterns = CAST(:purpose_patterns AS jsonb),
                updated_at = now()
            WHERE account_number = '4673' AND deleted_at IS NULL
            """
        ),
        {"purpose_patterns": json.dumps(filtered)},
    )
