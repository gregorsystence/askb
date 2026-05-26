"""Payments bb_posting_account + payment_entity buzzword seeds.

Revision ID: 0104_payments_posting_buzzwords
Revises: 0103_bb_finanzen_batch
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0104_payments_posting_buzzwords"
down_revision: Union[str, Sequence[str], None] = "0103_bb_finanzen_batch"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PAYMENT_BUZZWORDS: tuple[tuple[str, str, int, bool], ...] = (
    ("payment_entity_gmbh", r"\bgmbh\b", 80, True),
    ("payment_entity_ag", r"\bag\b", 70, True),
    ("payment_entity_ug", r"\bug\b", 65, True),
    ("payment_entity_kg", r"\bkg\b", 60, True),
    ("payment_entity_sepa", r"\bsepa\b", 50, True),
    ("payment_entity_ueberweisung", r"\b(überweisung|ueberweisung)\b", 55, True),
    ("payment_entity_rechnung", r"\brechnung\b", 75, True),
    ("payment_entity_honorar", r"\bhonorar\b", 65, True),
)


def upgrade() -> None:
    op.add_column("payments_stage_items", sa.Column("bb_posting_account", sa.String(length=16), nullable=True))
    op.add_column("accounts_payments", sa.Column("bb_posting_account", sa.String(length=16), nullable=True))

    conn = op.get_bind()
    for field_key, pattern, priority, is_regex in _PAYMENT_BUZZWORDS:
        conn.execute(
            sa.text(
                """
                INSERT INTO document_value_buzzwords
                    (id, field_key, locale, pattern, priority, is_regex, is_active, created_at, updated_at)
                SELECT gen_random_uuid(), CAST(:field_key AS varchar), 'de', :pattern, :priority, :is_regex, true, now(), now()
                WHERE NOT EXISTS (
                    SELECT 1 FROM document_value_buzzwords
                    WHERE field_key = CAST(:field_key AS varchar)
                      AND pattern = :pattern
                      AND deleted_at IS NULL
                )
                """
            ),
            {"field_key": field_key, "pattern": pattern, "priority": priority, "is_regex": is_regex},
        )


def downgrade() -> None:
    conn = op.get_bind()
    for field_key, pattern, _priority, _is_regex in _PAYMENT_BUZZWORDS:
        conn.execute(
            sa.text(
                "UPDATE document_value_buzzwords SET deleted_at = now() "
                "WHERE field_key = :field_key AND pattern = :pattern AND deleted_at IS NULL"
            ),
            {"field_key": field_key, "pattern": pattern},
        )
    op.drop_column("accounts_payments", "bb_posting_account")
    op.drop_column("payments_stage_items", "bb_posting_account")
