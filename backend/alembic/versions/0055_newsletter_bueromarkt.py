"""Newsletter sender buzzwords for bueromarkt-ag.de.

Revision ID: 0055_newsletter_bueromarkt
Revises: 0054_contractor_alt_emails
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0055_newsletter_bueromarkt"
down_revision: Union[str, Sequence[str], None] = "0054_contractor_alt_emails"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_BUZZWORDS = [
    ("b1b2c3d4-0001-4000-8000-000000000001", "de", "info@newsletter.bueromarkt-ag.de", 500, False),
    ("b1b2c3d4-0001-4000-8000-000000000002", "de", "newsletter.bueromarkt-ag.de", 490, False),
]


def upgrade() -> None:
    bind = op.get_bind()
    for buzz_id, locale, pattern, priority, is_regex in _BUZZWORDS:
        bind.execute(
            sa.text(
                """
                INSERT INTO document_value_buzzwords
                    (id, field_key, locale, pattern, priority, is_regex, is_active, created_at, updated_at)
                VALUES
                    (CAST(:id AS uuid), 'email_newsletter', :locale, :pattern, :priority, :is_regex, true, now(), now())
                ON CONFLICT (id) DO NOTHING
                """
            ),
            {
                "id": buzz_id,
                "locale": locale,
                "pattern": pattern,
                "priority": priority,
                "is_regex": is_regex,
            },
        )


def downgrade() -> None:
    bind = op.get_bind()
    for buzz_id, _, _, _, _ in _BUZZWORDS:
        bind.execute(
            sa.text("DELETE FROM document_value_buzzwords WHERE id = CAST(:id AS uuid)"),
            {"id": buzz_id},
        )
