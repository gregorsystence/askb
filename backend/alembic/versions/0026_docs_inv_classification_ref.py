"""Add classification and sender reference fields to documents_invoices.

Revision ID: 0026_docs_inv_class_ref
Revises: 0025_docs_inv_bb_sync
Create Date: 2026-05-16
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0026_docs_inv_class_ref"
down_revision: Union[str, Sequence[str], None] = "0025_docs_inv_bb_sync"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("documents_invoices", sa.Column("sender_reference_id", sa.String(length=64), nullable=True))
    op.add_column(
        "documents_invoices",
        sa.Column(
            "classification_status",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'not_finalized'"),
        ),
    )
    op.add_column("documents_invoices", sa.Column("classification_status_comment", sa.Text(), nullable=True))
    op.add_column("documents_invoices", sa.Column("classification_status_updated_at", sa.DateTime(timezone=True), nullable=True))

    op.create_index("ix_documents_invoices_sender_reference_id", "documents_invoices", ["sender_reference_id"], unique=False)
    op.create_index("ix_documents_invoices_classification_status", "documents_invoices", ["classification_status"], unique=False)

    op.alter_column("documents_invoices", "classification_status", server_default=None)


def downgrade() -> None:
    op.drop_index("ix_documents_invoices_classification_status", table_name="documents_invoices")
    op.drop_index("ix_documents_invoices_sender_reference_id", table_name="documents_invoices")
    op.drop_column("documents_invoices", "classification_status_updated_at")
    op.drop_column("documents_invoices", "classification_status_comment")
    op.drop_column("documents_invoices", "classification_status")
    op.drop_column("documents_invoices", "sender_reference_id")
