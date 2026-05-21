"""Microsoft invoice buzzwords: Rechnungsnummer E* format + Gebühren net.

Revision ID: 0061_microsoft_invoice_buzzwords
Revises: 0060_documents_invoices_currency
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0061_microsoft_invoice_buzzwords"
down_revision: Union[str, None] = "0060_documents_invoices_currency"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_BUZZWORDS: list[tuple[str, str, str, str, int, bool]] = [
    (
        "a1b2c3d4-1111-4222-8333-444455556661",
        "invoice_nr",
        "de",
        r"\brechnungsnummer\s*[:#\-]?\s*([A-Z][A-Z0-9/.\-]{8,})",
        330,
        True,
    ),
    (
        "a1b2c3d4-1111-4222-8333-444455556662",
        "invoice_nr",
        "de",
        r"\brechnungs[\s.\-]*nr\.?\s*[:#\-]?\s*([A-Z][A-Z0-9/.\-]{8,})",
        325,
        True,
    ),
    (
        "a1b2c3d4-1111-4222-8333-444455556663",
        "invoice_nr",
        "en",
        r"\binvoice\s*(?:number|no\.?|id)\s*[:#\-]?\s*([A-Z][A-Z0-9/.\-]{8,})",
        325,
        True,
    ),
    (
        "a1b2c3d4-1111-4222-8333-444455556664",
        "value_net_euro",
        "de",
        "gebühren",
        320,
        False,
    ),
    (
        "a1b2c3d4-1111-4222-8333-444455556665",
        "value_net_euro",
        "de",
        "gebuehren",
        320,
        False,
    ),
    (
        "a1b2c3d4-1111-4222-8333-444455556666",
        "value_net_euro",
        "en",
        "charges",
        310,
        False,
    ),
    (
        "a1b2c3d4-1111-4222-8333-444455556667",
        "value_net_euro",
        "en",
        "fees",
        310,
        False,
    ),
    (
        "a1b2c3d4-1111-4222-8333-444455556668",
        "value_net_euro",
        "de",
        r"\bgeb[uü]hren\s*[:#\-]?\s*(\d{1,3}(?:\.\d{3})*[.,]\d{2}|\d+[.,]\d{2})",
        340,
        True,
    ),
    (
        "a1b2c3d4-1111-4222-8333-444455556669",
        "value_net_euro",
        "en",
        r"\b(?:charges|fees)\s*[:#\-]?\s*(\d{1,3}(?:\.\d{3})*[.,]\d{2}|\d+[.,]\d{2})",
        335,
        True,
    ),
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
    ids = [row[0] for row in _BUZZWORDS]
    bind = op.get_bind()
    for buzz_id in ids:
        bind.execute(
            sa.text("DELETE FROM document_value_buzzwords WHERE id = CAST(:id AS uuid)"),
            {"id": buzz_id},
        )
