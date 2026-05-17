"""Add soft-delete column for document_types.

Revision ID: 0031_document_type_softdelete
Revises: 0030_docs_inv_amount_breakdown
Create Date: 2026-05-17
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0031_document_type_softdelete"
down_revision: Union[str, Sequence[str], None] = "0030_docs_inv_amount_breakdown"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("document_types", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("document_types", "deleted_at")

