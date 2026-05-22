"""Add documents.issue_date and hebebuehnenpass buzzwords.

Revision ID: 0078_documents_issue_date
Revises: 0077_mandant_contact_phones_aliases
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0078_documents_issue_date"
down_revision: Union[str, None] = "0077_mandant_contact_phones_aliases"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DOC_TYPE_BUZZWORDS = [
    (
        "e1e2e3e4-1111-4222-8333-444455556901",
        "doc_type_lift_platform_license",
        "de",
        r"\b(hebebuehnenpass|hebebühnenpass|hebebühnenschein|hebebuehnenschein)\b",
        355,
        True,
    ),
]


def upgrade() -> None:
    op.add_column("documents", sa.Column("issue_date", sa.Date(), nullable=True))
    op.execute(
        """
        UPDATE documents d
        SET issue_date = d.valid_from
        FROM document_types dt
        WHERE dt.id = d.document_type_id
          AND d.deleted_at IS NULL
          AND d.issue_date IS NULL
          AND d.valid_from IS NOT NULL
        """
    )
    conn = op.get_bind()
    for buzzword_id, field_key, lang, pattern, priority, is_regex in _DOC_TYPE_BUZZWORDS:
        exists = conn.execute(
            sa.text("SELECT 1 FROM document_value_buzzwords WHERE id = CAST(:id AS uuid)"),
            {"id": buzzword_id},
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
                "id": buzzword_id,
                "field_key": field_key,
                "lang": lang,
                "pattern": pattern,
                "priority": priority,
                "is_regex": is_regex,
            },
        )


def downgrade() -> None:
    conn = op.get_bind()
    for buzzword_id, *_rest in _DOC_TYPE_BUZZWORDS:
        conn.execute(
            sa.text("DELETE FROM document_value_buzzwords WHERE id = CAST(:id AS uuid)"),
            {"id": buzzword_id},
        )
    op.drop_column("documents", "issue_date")
