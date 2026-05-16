"""Add documents.content_hash for hash-based dedupe.

Revision ID: 0009_documents_content_hash
Revises: 0008_import_batch_text_cols
Create Date: 2026-05-13
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0009_documents_content_hash"
down_revision: Union[str, Sequence[str], None] = "0008_import_batch_text_cols"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("content_hash", sa.String(length=64), nullable=True))
    op.create_index("ux_documents_content_hash", "documents", ["content_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("ux_documents_content_hash", table_name="documents")
    op.drop_column("documents", "content_hash")
