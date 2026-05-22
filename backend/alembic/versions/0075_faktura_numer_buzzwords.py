"""Polish Faktura numer invoice_nr buzzwords.

Revision ID: 0075_faktura_numer_buzzwords
Revises: 0074_invoice_summary_amount_buzzwords
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0075_faktura_numer_buzzwords"
down_revision: Union[str, None] = "0074_invoice_summary_amount_buzzwords"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_BUZZWORDS: list[tuple[str, str, str, str, int, bool]] = [
    (
        "d1d2d3d4-4444-4222-8333-444455556661",
        "invoice_nr",
        "pl",
        r"\bfaktura\s+numer\s*[:#\-/]?\s*(?:/\s*)?\n?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
        350,
        True,
    ),
    ("d1d2d2d4-4444-4222-8333-444455556662", "invoice_nr", "pl", "faktura numer", 330, False),
]


def upgrade() -> None:
    bind = op.get_bind()
    for buzz_id, field_key, locale, pattern, priority, is_regex in _BUZZWORDS:
        exists = bind.execute(
            sa.text("SELECT 1 FROM document_value_buzzwords WHERE id = CAST(:id AS uuid)"),
            {"id": buzz_id},
        ).scalar_one_or_none()
        if exists:
            continue
        bind.execute(
            sa.text(
                """
                INSERT INTO document_value_buzzwords
                    (id, field_key, locale, pattern, priority, is_regex, is_active, created_at, updated_at)
                VALUES
                    (CAST(:id AS uuid), :field_key, :locale, :pattern, :priority, :is_regex, true, now(), now())
                """
            ),
            {
                "id": buzz_id,
                "field_key": field_key,
                "locale": locale,
                "pattern": pattern,
                "priority": priority,
                "is_regex": is_regex,
            },
        )


def downgrade() -> None:
    bind = op.get_bind()
    for buzz_id, *_rest in _BUZZWORDS:
        bind.execute(
            sa.text("DELETE FROM document_value_buzzwords WHERE id = CAST(:id AS uuid)"),
            {"id": buzz_id},
        )
