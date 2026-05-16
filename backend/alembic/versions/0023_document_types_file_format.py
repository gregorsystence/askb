"""Add file_format to document_types with PDF backfill.

Revision ID: 0023_document_types_file_format
Revises: 0022_trade_registration_enum
Create Date: 2026-05-16
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0023_document_types_file_format"
down_revision: Union[str, Sequence[str], None] = "0022_trade_registration_enum"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "document_types",
        sa.Column("file_format", sa.String(length=16), nullable=True),
    )
    op.execute(sa.text("UPDATE document_types SET file_format = 'PDF' WHERE file_format IS NULL"))
    op.alter_column("document_types", "file_format", nullable=False)


def downgrade() -> None:
    op.drop_column("document_types", "file_format")
