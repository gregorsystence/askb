"""Add sharepoint_item_id to documents for import sync lookups.

Revision ID: 0013_doc_sharepoint_item
Revises: 0012_tax_certificate_enum
Create Date: 2026-05-14
"""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0013_doc_sharepoint_item"
down_revision: Union[str, Sequence[str], None] = "0012_tax_certificate_enum"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("sharepoint_item_id", sa.String(length=128), nullable=True),
    )
    op.create_index(
        "ix_documents_sharepoint_item_id",
        "documents",
        ["sharepoint_item_id"],
        unique=False,
    )
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, notes FROM documents WHERE notes IS NOT NULL AND notes != ''")
    ).fetchall()
    for row in rows:
        try:
            payload = json.loads(row.notes)
        except (json.JSONDecodeError, TypeError):
            continue
        sid = payload.get("sharepoint_item_id")
        if sid and isinstance(sid, str):
            bind.execute(
                sa.text(
                    "UPDATE documents SET sharepoint_item_id = :sid WHERE id = :id"
                ),
                {"sid": sid[:128], "id": row.id},
            )


def downgrade() -> None:
    op.drop_index("ix_documents_sharepoint_item_id", table_name="documents")
    op.drop_column("documents", "sharepoint_item_id")
