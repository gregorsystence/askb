"""Add invoice_correct columns and mail_stage conversation_id.

Revision ID: 0081_documents_invoices_invoice_correct
Revises: 0080_suppliers_kundennummer
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0081_documents_invoices_invoice_correct"
down_revision: Union[str, Sequence[str], None] = "0080_suppliers_kundennummer"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "documents_invoices",
        sa.Column("invoice_correct", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column(
        "documents_invoices",
        sa.Column("invoice_correct_reason", sa.Text(), nullable=True),
    )
    op.add_column(
        "documents_invoices",
        sa.Column("invoice_correct_source", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "documents_invoices",
        sa.Column("invoice_correct_updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_documents_invoices_invoice_correct",
        "documents_invoices",
        ["invoice_correct"],
        unique=False,
    )
    op.add_column(
        "mail_stage_items",
        sa.Column("conversation_id", sa.String(length=255), nullable=True),
    )
    op.create_index(
        "ix_mail_stage_items_conversation_id",
        "mail_stage_items",
        ["conversation_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_mail_stage_items_conversation_id", table_name="mail_stage_items")
    op.drop_column("mail_stage_items", "conversation_id")
    op.drop_index("ix_documents_invoices_invoice_correct", table_name="documents_invoices")
    op.drop_column("documents_invoices", "invoice_correct_updated_at")
    op.drop_column("documents_invoices", "invoice_correct_source")
    op.drop_column("documents_invoices", "invoice_correct_reason")
    op.drop_column("documents_invoices", "invoice_correct")
