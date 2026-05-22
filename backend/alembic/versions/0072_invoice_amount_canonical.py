"""Drop value_euro; seed amount buzzwords for gross/vat.

Revision ID: 0072_invoice_amount_canonical
Revises: 0071_lift_platform_no_expiry
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0072_invoice_amount_canonical"
down_revision: Union[str, None] = "0071_lift_platform_no_expiry"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_BUZZWORDS: list[tuple[str, str, str, str, int, bool]] = [
    ("b1b2c3d4-2222-4222-8333-444455556661", "value_gross_euro", "de", "brutto", 320, False),
    ("b1b2c3d4-2222-4222-8333-444455556662", "value_gross_euro", "de", "gesamt", 315, False),
    ("b1b2c3d4-2222-4222-8333-444455556663", "value_gross_euro", "pl", "kwota do zaplaty", 330, False),
    ("b1b2c3d4-2222-4222-8333-444455556664", "value_gross_euro", "en", "amount due", 325, False),
    ("b1b2c3d4-2222-4222-8333-444455556665", "value_vat_euro", "de", "mwst", 320, False),
    ("b1b2c3d4-2222-4222-8333-444455556666", "value_vat_euro", "de", "ust", 320, False),
    ("b1b2c3d4-2222-4222-8333-444455556667", "value_vat_euro", "pl", "podatek", 310, False),
    ("b1b2c3d4-2222-4222-8333-444455556668", "value_vat_euro", "en", "vat", 310, False),
    (
        "b1b2c3d4-2222-4222-8333-444455556669",
        "value_vat_euro",
        "de",
        r"\b(?:mwst|ust|vat)\s*[:#\-]?\s*(\d{1,3}(?:\.\d{3})*[.,]\d{2}|\d+[.,]\d{2})",
        340,
        True,
    ),
]


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            UPDATE documents_invoices
            SET value_gross_euro = COALESCE(value_gross_euro, value_euro)
            WHERE deleted_at IS NULL AND value_gross_euro IS NULL AND value_euro IS NOT NULL
            """
        )
    )
    op.drop_column("documents_invoices", "value_euro")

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
    op.add_column("documents_invoices", sa.Column("value_euro", sa.Numeric(12, 2), nullable=True))
    bind.execute(
        sa.text(
            """
            UPDATE documents_invoices
            SET value_euro = value_gross_euro
            WHERE value_euro IS NULL AND value_gross_euro IS NOT NULL
            """
        )
    )
    for buzz_id, *_rest in _BUZZWORDS:
        bind.execute(
            sa.text("DELETE FROM document_value_buzzwords WHERE id = CAST(:id AS uuid)"),
            {"id": buzz_id},
        )
