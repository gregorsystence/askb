"""Contractor portrait path column.

Revision ID: 0069_contractor_photo
Revises: 0068_storage_paths
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0069_contractor_photo"
down_revision: Union[str, None] = "0068_storage_paths"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("contractors", sa.Column("contractor_photo_path", sa.String(length=512), nullable=True))


def downgrade() -> None:
    op.drop_column("contractors", "contractor_photo_path")
