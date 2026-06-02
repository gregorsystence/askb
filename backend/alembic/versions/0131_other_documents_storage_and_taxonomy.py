"""0131 — Andere Dokumente: documents_other taxonomy/metadata + other->documents_other.

Additive:
* Adds LLM metadata + decoupled taxonomy columns to ``documents_other``
  (``title``, ``summary``, ``document_modified_date``, ``category_id`` FK to
  ``documents_categories``, ``keywords`` text[]).
* Switches the existing ``other`` document type storage routing from the
  ``documents_suscheine`` default to ``documents_other`` so the deliberate
  "Sonstiges Dokument" fallback becomes commit-eligible. ``other_proof``
  (Scheine) is intentionally NOT touched.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0131_other_documents_storage_and_taxonomy"
down_revision: Union[str, Sequence[str], None] = "0130_document_taxonomy"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("documents_other", sa.Column("title", sa.String(length=512), nullable=True))
    op.add_column("documents_other", sa.Column("summary", sa.Text(), nullable=True))
    op.add_column("documents_other", sa.Column("document_modified_date", sa.TIMESTAMP(timezone=True), nullable=True))
    op.add_column(
        "documents_other",
        sa.Column("category_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column("documents_other", sa.Column("keywords", postgresql.ARRAY(sa.String(length=200)), nullable=True))
    op.create_foreign_key(
        "fk_documents_other_category",
        "documents_other",
        "documents_categories",
        ["category_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_documents_other_category", "documents_other", ["category_id"], unique=False)

    # Route the deliberate "other" fallback into documents_other (other_proof stays scheine).
    op.get_bind().execute(
        sa.text(
            """
            UPDATE document_types
               SET storage_data_table = 'documents_other',
                   storage_target_table = 'documents_other',
                   updated_at = now()
             WHERE code = 'other' AND deleted_at IS NULL
            """
        )
    )


def downgrade() -> None:
    op.get_bind().execute(
        sa.text(
            """
            UPDATE document_types
               SET storage_data_table = 'documents',
                   storage_target_table = 'documents',
                   updated_at = now()
             WHERE code = 'other' AND deleted_at IS NULL
            """
        )
    )
    op.drop_index("ix_documents_other_category", table_name="documents_other")
    op.drop_constraint("fk_documents_other_category", "documents_other", type_="foreignkey")
    op.drop_column("documents_other", "keywords")
    op.drop_column("documents_other", "category_id")
    op.drop_column("documents_other", "document_modified_date")
    op.drop_column("documents_other", "summary")
    op.drop_column("documents_other", "title")
