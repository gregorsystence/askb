"""Add sharepoint copy status fields to documents.

Revision ID: 0039_sp_copy_status
Revises: 0038_docs_new_filename
Create Date: 2026-05-18
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0039_sp_copy_status"
down_revision: Union[str, Sequence[str], None] = "0038_docs_new_filename"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("sharepoint_copy_status", sa.String(length=32), nullable=True))
    op.add_column("documents", sa.Column("sharepoint_copy_attempts", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("documents", sa.Column("sharepoint_copy_last_error", sa.Text(), nullable=True))
    op.add_column("documents", sa.Column("sharepoint_copy_last_attempt_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("documents", sa.Column("sharepoint_copy_next_retry_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_documents_sp_copy_status", "documents", ["sharepoint_copy_status"], unique=False)
    op.alter_column("documents", "sharepoint_copy_attempts", server_default=None)


def downgrade() -> None:
    op.drop_index("ix_documents_sp_copy_status", table_name="documents")
    op.drop_column("documents", "sharepoint_copy_next_retry_at")
    op.drop_column("documents", "sharepoint_copy_last_attempt_at")
    op.drop_column("documents", "sharepoint_copy_last_error")
    op.drop_column("documents", "sharepoint_copy_attempts")
    op.drop_column("documents", "sharepoint_copy_status")
