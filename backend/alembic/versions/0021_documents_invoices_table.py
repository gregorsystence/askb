"""Create documents_invoices table for invoice domain metadata.

Revision ID: 0021_documents_invoices_table
Revises: 0020_first_aid_certificate_enum
Create Date: 2026-05-16
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0021_documents_invoices_table"
down_revision: Union[str, Sequence[str], None] = "0020_first_aid_certificate_enum"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "documents_invoices",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sender_type", sa.String(length=32), nullable=True),
        sa.Column("invoice_type", sa.String(length=32), nullable=True),
        sa.Column("paid_status", sa.String(length=32), nullable=True),
        sa.Column("value_euro", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("invoice_date", sa.Date(), nullable=True),
        sa.Column("invoice_nr", sa.String(length=128), nullable=True),
        sa.Column("sender_name", sa.String(length=255), nullable=True),
        sa.Column("sender_firstname", sa.String(length=255), nullable=True),
        sa.Column("sender_company", sa.String(length=255), nullable=True),
        sa.Column("sender_street", sa.String(length=255), nullable=True),
        sa.Column("sender_email", sa.String(length=255), nullable=True),
        sa.Column("sender_hausnr", sa.String(length=64), nullable=True),
        sa.Column("sender_plz", sa.String(length=32), nullable=True),
        sa.Column("sender_city", sa.String(length=255), nullable=True),
        sa.Column("sender_country", sa.String(length=128), nullable=True),
        sa.Column("recipient_name", sa.String(length=255), nullable=True),
        sa.Column("recipient_firstname", sa.String(length=255), nullable=True),
        sa.Column("recipient_company", sa.String(length=255), nullable=True),
        sa.Column("recipient_street", sa.String(length=255), nullable=True),
        sa.Column("recipient_hausnr", sa.String(length=64), nullable=True),
        sa.Column("recipient_city", sa.String(length=255), nullable=True),
        sa.Column("recipient_plz", sa.String(length=32), nullable=True),
        sa.Column("recipient_country", sa.String(length=128), nullable=True),
        sa.Column("source_stage_item_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id", name="uq_documents_invoices_document_id"),
    )
    op.create_index("ix_documents_invoices_document_id", "documents_invoices", ["document_id"], unique=False)
    op.create_index("ix_documents_invoices_invoice_nr", "documents_invoices", ["invoice_nr"], unique=False)
    op.create_index("ix_documents_invoices_invoice_type", "documents_invoices", ["invoice_type"], unique=False)
    op.create_index("ix_documents_invoices_paid_status", "documents_invoices", ["paid_status"], unique=False)
    op.create_index("ix_documents_invoices_sender_invoice_type", "documents_invoices", ["sender_type", "invoice_type"], unique=False)
    op.create_index("ix_documents_invoices_sender_type", "documents_invoices", ["sender_type"], unique=False)
    op.create_index("ix_documents_invoices_source_stage_item_id", "documents_invoices", ["source_stage_item_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_documents_invoices_source_stage_item_id", table_name="documents_invoices")
    op.drop_index("ix_documents_invoices_sender_type", table_name="documents_invoices")
    op.drop_index("ix_documents_invoices_sender_invoice_type", table_name="documents_invoices")
    op.drop_index("ix_documents_invoices_paid_status", table_name="documents_invoices")
    op.drop_index("ix_documents_invoices_invoice_type", table_name="documents_invoices")
    op.drop_index("ix_documents_invoices_invoice_nr", table_name="documents_invoices")
    op.drop_index("ix_documents_invoices_document_id", table_name="documents_invoices")
    op.drop_table("documents_invoices")
