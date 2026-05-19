"""Add new_filename column to documents.

Revision ID: 0038_docs_new_filename
Revises: 0037_supplier_contact_fields
Create Date: 2026-05-18
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0038_docs_new_filename"
down_revision: Union[str, Sequence[str], None] = "0037_supplier_contact_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("new_filename", sa.String(length=512), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "new_filename")
