"""Compound doc-type buzzwords: first aid, §13b, steuerschuldnerschaft.

Revision ID: 0076_doc_type_compound_buzzwords
Revises: 0075_faktura_numer_buzzwords
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0076_doc_type_compound_buzzwords"
down_revision: Union[str, None] = "0075_faktura_numer_buzzwords"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DOC_TYPE_BUZZWORDS = [
    (
        "d1d2d3d4-1111-4222-8333-444455556101",
        "doc_type_tax_certificate",
        "de",
        r"\b(steuerschuldnerschaft|§\s*13\s*b|13b\s*ustg)\b",
        385,
        True,
    ),
    (
        "d1d2d3d4-1111-4222-8333-444455556102",
        "doc_type_first_aid_certificate",
        "de",
        r"\b(ersthelfer(?:in)?|erste\s+hilfe)\b",
        335,
        True,
    ),
    (
        "d1d2d3d4-1111-4222-8333-444455556103",
        "doc_type_first_aid_certificate",
        "pl",
        r"\b(pierwsza\s+pomoc|pierwszej\s+pomocy)\b",
        330,
        True,
    ),
    (
        "d1d2d3d4-1111-4222-8333-444455556104",
        "doc_type_first_aid_certificate",
        "en",
        r"\bfirst\s+aid\b",
        325,
        True,
    ),
    (
        "d1d2d3d4-1111-4222-8333-444455556105",
        "doc_type_welder_pass",
        "pl",
        r"\b(świadectwo\s+spawacza|spawacz)\b",
        332,
        True,
    ),
]


def upgrade() -> None:
    conn = op.get_bind()
    for row_id, field_key, lang, pattern, priority, is_regex in _DOC_TYPE_BUZZWORDS:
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
    for row_id, *_ in _DOC_TYPE_BUZZWORDS:
        conn.execute(
            sa.text("DELETE FROM document_value_buzzwords WHERE id = CAST(:id AS uuid)"),
            {"id": row_id},
        )
