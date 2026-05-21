"""Migration: documents_bank_statements + bank_statement routing.

Revision ID: 0064_bank_statements
Revises: 0063_mandant_banken
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0064_bank_statements"
down_revision: Union[str, None] = "0063_mandant_banken"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "documents_bank_statements",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("storage_data_table", sa.String(length=64), nullable=False, server_default="documents_bank_statements"),
        sa.Column("file_path", sa.String(length=1024), nullable=True),
        sa.Column("original_filename", sa.String(length=512), nullable=True),
        sa.Column("new_filename", sa.String(length=512), nullable=True),
        sa.Column("mime_type", sa.String(length=128), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("source_file_path", sa.String(length=1024), nullable=True),
        sa.Column("source_original_filename", sa.String(length=512), nullable=True),
        sa.Column("source_mime_type", sa.String(length=128), nullable=True),
        sa.Column("mandant_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("bank_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("iban", sa.String(length=64), nullable=True),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column("document_text_original", sa.Text(), nullable=True),
        sa.Column("document_text_german", sa.Text(), nullable=True),
        sa.Column("source_stage_item_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source_email_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("mailbox", sa.String(length=255), nullable=True),
        sa.Column("message_id_o365", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["bank_id"], ["mandant_banken.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["source_email_id"], ["documents_emails.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_documents_bank_statements_storage_data_table", "documents_bank_statements", ["storage_data_table"], unique=False)
    op.create_index("ix_documents_bank_statements_content_hash", "documents_bank_statements", ["content_hash"], unique=False)
    op.create_index("ix_documents_bank_statements_mandant_id", "documents_bank_statements", ["mandant_id"], unique=False)
    op.create_index("ix_documents_bank_statements_bank_id", "documents_bank_statements", ["bank_id"], unique=False)
    op.create_index("ix_documents_bank_statements_iban", "documents_bank_statements", ["iban"], unique=False)
    op.create_index("ix_documents_bank_statements_source_stage_item_id", "documents_bank_statements", ["source_stage_item_id"], unique=False)
    op.create_index("ix_documents_bank_statements_source_email_id", "documents_bank_statements", ["source_email_id"], unique=False)
    op.create_index("ix_documents_bank_statements_mailbox", "documents_bank_statements", ["mailbox"], unique=False)
    op.create_index("ix_documents_bank_statements_message_id_o365", "documents_bank_statements", ["message_id_o365"], unique=False)
    op.create_index(
        "ix_documents_bank_statements_mailbox_message",
        "documents_bank_statements",
        ["mailbox", "message_id_o365"],
        unique=False,
    )

    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            UPDATE document_types
            SET storage_data_table = 'documents_bank_statements'
            WHERE code = 'bank_statement'
            """
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            UPDATE document_types
            SET storage_data_table = COALESCE(storage_target_table, 'documents')
            WHERE code = 'bank_statement'
            """
        )
    )
    op.drop_index("ix_documents_bank_statements_mailbox_message", table_name="documents_bank_statements")
    op.drop_index("ix_documents_bank_statements_message_id_o365", table_name="documents_bank_statements")
    op.drop_index("ix_documents_bank_statements_mailbox", table_name="documents_bank_statements")
    op.drop_index("ix_documents_bank_statements_source_email_id", table_name="documents_bank_statements")
    op.drop_index("ix_documents_bank_statements_source_stage_item_id", table_name="documents_bank_statements")
    op.drop_index("ix_documents_bank_statements_iban", table_name="documents_bank_statements")
    op.drop_index("ix_documents_bank_statements_bank_id", table_name="documents_bank_statements")
    op.drop_index("ix_documents_bank_statements_mandant_id", table_name="documents_bank_statements")
    op.drop_index("ix_documents_bank_statements_content_hash", table_name="documents_bank_statements")
    op.drop_index("ix_documents_bank_statements_storage_data_table", table_name="documents_bank_statements")
    op.drop_table("documents_bank_statements")
