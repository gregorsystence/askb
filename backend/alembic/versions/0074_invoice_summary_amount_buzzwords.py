"""Generic invoice summary amount buzzwords (Gebühren/MwSt/Summe).

Revision ID: 0074_invoice_summary_amount_buzzwords
Revises: 0073_mail_to_classify_direction
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0074_invoice_summary_amount_buzzwords"
down_revision: Union[str, None] = "0073_mail_to_classify_direction"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_BUZZWORDS: list[tuple[str, str, str, str, int, bool]] = [
    ("c1c2c3d4-3333-4222-8333-444455556661", "value_gross_euro", "de", "summe", 330, False),
    (
        "c1c2c3d4-3333-4222-8333-444455556662",
        "value_gross_euro",
        "de",
        r"\bsumme\s*[:#\-]?\s*(\d{1,3}(?:[.\s']\d{3})*[.,]\d{2}|\d+[.,]\d{2})",
        345,
        True,
    ),
    (
        "c1c2c3d4-3333-4222-8333-444455556663",
        "value_net_euro",
        "de",
        r"\babrechnungszusammenfassung[\s\S]{0,220}?\bgeb[uü]hren\s*[:#\-]?\s*(\d{1,3}(?:[.\s']\d{3})*[.,]\d{2}|\d+[.,]\d{2})",
        350,
        True,
    ),
    (
        "c1c2c3d4-3333-4222-8333-444455556664",
        "value_vat_euro",
        "de",
        r"\babrechnungszusammenfassung[\s\S]{0,220}?\b(?:mwst\.?|ust\.?)\s*[:#\-]?\s*(\d{1,3}(?:[.\s']\d{3})*[.,]\d{2}|\d+[.,]\d{2})",
        350,
        True,
    ),
    (
        "c1c2c3d4-3333-4222-8333-444455556665",
        "value_gross_euro",
        "de",
        r"\babrechnungszusammenfassung[\s\S]{0,220}?\bsumme\s*[:#\-]?\s*(\d{1,3}(?:[.\s']\d{3})*[.,]\d{2}|\d+[.,]\d{2})",
        350,
        True,
    ),
    ("c1c2c3d4-3333-4222-8333-444455556666", "value_net_euro", "en", "charges", 320, False),
    ("c1c2c3d4-3333-4222-8333-444455556667", "value_gross_euro", "en", "total", 320, False),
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
