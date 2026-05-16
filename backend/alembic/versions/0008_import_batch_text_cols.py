"""Widen import_batches source_label and notes to TEXT.

Revision ID: 0008_import_batch_text_cols
Revises: 0007_req_expiry_date
Create Date: 2026-05-13
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0008_import_batch_text_cols"
down_revision: Union[str, Sequence[str], None] = "0007_req_expiry_date"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "import_batches",
        "source_label",
        existing_type=sa.String(length=255),
        type_=sa.Text(),
        existing_nullable=True,
    )
    op.alter_column(
        "import_batches",
        "notes",
        existing_type=sa.String(length=1024),
        type_=sa.Text(),
        existing_nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "import_batches",
        "notes",
        existing_type=sa.Text(),
        type_=sa.String(length=1024),
        existing_nullable=True,
    )
    op.alter_column(
        "import_batches",
        "source_label",
        existing_type=sa.Text(),
        type_=sa.String(length=255),
        existing_nullable=True,
    )
