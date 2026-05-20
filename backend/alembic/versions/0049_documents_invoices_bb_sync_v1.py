"""Add BB sync v1 columns to documents_invoices.

Revision ID: 0049_docs_inv_bb_sync_v1
Revises: 0048_drop_mail_commit_audit
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0049_docs_inv_bb_sync_v1"
down_revision: Union[str, Sequence[str], None] = "0048_drop_mail_commit_audit"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "documents_invoices",
        sa.Column("bb_present", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "documents_invoices",
        sa.Column("bb_posting_account", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "documents_invoices",
        sa.Column("bb_posting_account_remote", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "documents_invoices",
        sa.Column("bb_posting_account_set", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "documents_invoices",
        sa.Column("bb_paid", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "documents_invoices",
        sa.Column("bb_match_confidence", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "documents_invoices",
        sa.Column("bb_last_pull_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "documents_invoices",
        sa.Column("bb_last_action", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "documents_invoices",
        sa.Column("bb_last_response", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    op.create_index("ix_documents_invoices_bb_present", "documents_invoices", ["bb_present"], unique=False)
    op.create_index("ix_documents_invoices_bb_paid", "documents_invoices", ["bb_paid"], unique=False)
    op.create_index(
        "ix_documents_invoices_bb_posting_account_set",
        "documents_invoices",
        ["bb_posting_account_set"],
        unique=False,
    )

    op.alter_column("documents_invoices", "bb_present", server_default=None)
    op.alter_column("documents_invoices", "bb_posting_account_set", server_default=None)
    op.alter_column("documents_invoices", "bb_paid", server_default=None)


def downgrade() -> None:
    op.drop_index("ix_documents_invoices_bb_posting_account_set", table_name="documents_invoices")
    op.drop_index("ix_documents_invoices_bb_paid", table_name="documents_invoices")
    op.drop_index("ix_documents_invoices_bb_present", table_name="documents_invoices")
    op.drop_column("documents_invoices", "bb_last_response")
    op.drop_column("documents_invoices", "bb_last_action")
    op.drop_column("documents_invoices", "bb_last_pull_at")
    op.drop_column("documents_invoices", "bb_match_confidence")
    op.drop_column("documents_invoices", "bb_paid")
    op.drop_column("documents_invoices", "bb_posting_account_set")
    op.drop_column("documents_invoices", "bb_posting_account_remote")
    op.drop_column("documents_invoices", "bb_posting_account")
    op.drop_column("documents_invoices", "bb_present")
