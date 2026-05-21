"""documents_customer table and customer-proof routing metadata.

Revision ID: 0056_documents_customer
Revises: 0055_newsletter_bueromarkt
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0056_documents_customer"
down_revision: Union[str, Sequence[str], None] = "0055_newsletter_bueromarkt"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "documents_customer",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("storage_data_table", sa.String(length=64), nullable=False, server_default="documents_customer"),
        sa.Column("document_type_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("customer_contact_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("mandant_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("file_path", sa.String(length=1024), nullable=False),
        sa.Column("original_filename", sa.String(length=512), nullable=False),
        sa.Column("new_filename", sa.String(length=512), nullable=True),
        sa.Column("mime_type", sa.String(length=128), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("source_file_path", sa.String(length=1024), nullable=True),
        sa.Column("source_original_filename", sa.String(length=512), nullable=True),
        sa.Column("source_mime_type", sa.String(length=128), nullable=True),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="email"),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("reference_no", sa.String(length=128), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("ocr_text", sa.Text(), nullable=True),
        sa.Column("translation_text_de", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="assigned"),
        sa.Column("review_status", sa.String(length=32), nullable=False, server_default="classified"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("source_stage_item_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["document_type_id"], ["document_types.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["customer_contact_id"], ["customer_contacts.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_documents_customer_storage_data_table", "documents_customer", ["storage_data_table"], unique=False)
    op.create_index("ix_documents_customer_customer_id", "documents_customer", ["customer_id"], unique=False)
    op.create_index("ix_documents_customer_customer_contact_id", "documents_customer", ["customer_contact_id"], unique=False)
    op.create_index("ix_documents_customer_mandant_id", "documents_customer", ["mandant_id"], unique=False)
    op.create_index("ix_documents_customer_content_hash", "documents_customer", ["content_hash"], unique=False)
    op.create_index("ix_documents_customer_type_expiry", "documents_customer", ["document_type_id", "valid_until"], unique=False)
    op.create_index("ix_documents_customer_customer_type", "documents_customer", ["customer_id", "document_type_id"], unique=False)
    op.create_index("ix_documents_customer_source_stage_item_id", "documents_customer", ["source_stage_item_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_documents_customer_source_stage_item_id", table_name="documents_customer")
    op.drop_index("ix_documents_customer_customer_type", table_name="documents_customer")
    op.drop_index("ix_documents_customer_type_expiry", table_name="documents_customer")
    op.drop_index("ix_documents_customer_content_hash", table_name="documents_customer")
    op.drop_index("ix_documents_customer_mandant_id", table_name="documents_customer")
    op.drop_index("ix_documents_customer_customer_contact_id", table_name="documents_customer")
    op.drop_index("ix_documents_customer_customer_id", table_name="documents_customer")
    op.drop_index("ix_documents_customer_storage_data_table", table_name="documents_customer")
    op.drop_table("documents_customer")
