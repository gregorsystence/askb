"""Add gen_random_uuid default to document_value_buzzwords.id.

Revision ID: 0100_document_value_buzzwords_id_default
Revises: 0099_order_subunternehmer
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0100_document_value_buzzwords_id_default"
down_revision: Union[str, Sequence[str], None] = "0099_order_subunternehmer"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "document_value_buzzwords",
        "id",
        server_default=sa.text("gen_random_uuid()"),
        existing_type=sa.UUID(),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "document_value_buzzwords",
        "id",
        server_default=None,
        existing_type=sa.UUID(),
        existing_nullable=False,
    )
