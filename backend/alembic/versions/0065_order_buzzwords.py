"""Order number buzzwords for purchase_order matcher.

Revision ID: 0065_order_buzzwords
Revises: 0064_bank_statements
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0065_order_buzzwords"
down_revision: Union[str, None] = "0064_bank_statements"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_BUZZWORDS = [
    (
        "b1b2c3d4-2222-4222-8333-444455556661",
        "order_number",
        "de",
        r"\bbestell(?:nummer|nr\.?)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
        330,
        True,
    ),
    (
        "b1b2c3d4-2222-4222-8333-444455556662",
        "order_number",
        "en",
        r"\bpurchase\s+order\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
        325,
        True,
    ),
    (
        "b1b2c3d4-2222-4222-8333-444455556663",
        "order_number",
        "en",
        r"\bpo\s*(?:number|nr\.?|#)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
        320,
        True,
    ),
]


def upgrade() -> None:
    conn = op.get_bind()
    for row_id, field_key, lang, pattern, priority, is_regex in _BUZZWORDS:
        exists = conn.execute(
            sa.text("SELECT 1 FROM document_value_buzzwords WHERE id = CAST(:id AS uuid)"),
            {"id": row_id},
        ).scalar()
        if exists:
            continue
        conn.execute(
            sa.text(
                """
                INSERT INTO document_value_buzzwords
                    (id, field_key, locale, pattern, priority, is_active, is_regex, created_at, updated_at)
                VALUES
                    (CAST(:id AS uuid), :field_key, :lang, :pattern, :priority, true, :is_regex, now(), now())
                """
            ),
            {
                "id": row_id,
                "field_key": field_key,
                "lang": lang,
                "pattern": pattern,
                "priority": priority,
                "is_regex": is_regex,
            },
        )


def downgrade() -> None:
    conn = op.get_bind()
    for row_id, *_ in _BUZZWORDS:
        conn.execute(
            sa.text("DELETE FROM document_value_buzzwords WHERE id = CAST(:id AS uuid)"),
            {"id": row_id},
        )
