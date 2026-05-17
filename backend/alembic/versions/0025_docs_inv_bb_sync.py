"""Add Buchhaltungsbutler sync fields to documents_invoices.

Revision ID: 0025_docs_inv_bb_sync
Revises: 0024_documents_emails_v2
Create Date: 2026-05-16
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0025_docs_inv_bb_sync"
down_revision: Union[str, Sequence[str], None] = "0024_documents_emails_v2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("documents_invoices", sa.Column("is_booked", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("documents_invoices", sa.Column("booked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("documents_invoices", sa.Column("bb_sync_status", sa.String(length=32), nullable=True))
    op.add_column("documents_invoices", sa.Column("bb_last_push_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("documents_invoices", sa.Column("bb_last_error", sa.Text(), nullable=True))
    op.add_column("documents_invoices", sa.Column("bb_external_id", sa.String(length=128), nullable=True))

    op.create_index("ix_documents_invoices_is_booked", "documents_invoices", ["is_booked"], unique=False)
    op.create_index("ix_documents_invoices_bb_sync_status", "documents_invoices", ["bb_sync_status"], unique=False)
    op.create_index("ix_documents_invoices_bb_external_id", "documents_invoices", ["bb_external_id"], unique=False)

    op.alter_column("documents_invoices", "is_booked", server_default=None)


def downgrade() -> None:
    op.drop_index("ix_documents_invoices_bb_external_id", table_name="documents_invoices")
    op.drop_index("ix_documents_invoices_bb_sync_status", table_name="documents_invoices")
    op.drop_index("ix_documents_invoices_is_booked", table_name="documents_invoices")
    op.drop_column("documents_invoices", "bb_external_id")
    op.drop_column("documents_invoices", "bb_last_error")
    op.drop_column("documents_invoices", "bb_last_push_at")
    op.drop_column("documents_invoices", "bb_sync_status")
    op.drop_column("documents_invoices", "booked_at")
    op.drop_column("documents_invoices", "is_booked")
