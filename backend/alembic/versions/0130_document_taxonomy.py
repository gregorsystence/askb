"""0130 — Standalone document taxonomy (categories + keywords), additive.

Creates two decoupled vocabulary tables:

* ``documents_categories`` — hierarchical category tree (adjacency list:
  ``parent_id`` self-FK, cached ``level`` + materialized ``path``).
* ``documents_keywords`` — flat keyword vocabulary (WordPress-tag style).

Neither table references any document table. Document tables reference the
taxonomy (later migration). Purely additive; nothing existing is changed.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0130_document_taxonomy"
down_revision: Union[str, Sequence[str], None] = "0129_contract_subtype_signature_hierarchy"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "documents_categories",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("parent_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("slug", sa.String(length=200), nullable=False),
        sa.Column("level", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("path", sa.String(length=1024), nullable=False, server_default=""),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["parent_id"], ["documents_categories.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("parent_id", "slug", name="uq_documents_categories_parent_slug"),
    )
    op.create_index("ix_documents_categories_parent", "documents_categories", ["parent_id"], unique=False)
    op.create_index("ix_documents_categories_path", "documents_categories", ["path"], unique=False)
    op.create_index("ix_documents_categories_active", "documents_categories", ["is_active"], unique=False)

    op.create_table(
        "documents_keywords",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("slug", sa.String(length=200), nullable=False),
        sa.Column("usage_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug", name="uq_documents_keywords_slug"),
    )
    op.create_index("ix_documents_keywords_slug", "documents_keywords", ["slug"], unique=False)
    op.create_index("ix_documents_keywords_active", "documents_keywords", ["is_active"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_documents_keywords_active", table_name="documents_keywords")
    op.drop_index("ix_documents_keywords_slug", table_name="documents_keywords")
    op.drop_table("documents_keywords")
    op.drop_index("ix_documents_categories_active", table_name="documents_categories")
    op.drop_index("ix_documents_categories_path", table_name="documents_categories")
    op.drop_index("ix_documents_categories_parent", table_name="documents_categories")
    op.drop_table("documents_categories")
