"""Add Stage-1 mail import tables.

Revision ID: 0015_mail_stage1_tables
Revises: 0014_customers_firm_contacts
Create Date: 2026-05-14
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0015_mail_stage1_tables"
down_revision: Union[str, Sequence[str], None] = "0014_customers_firm_contacts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "mail_stage_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("mailbox", sa.String(length=255), nullable=False),
        sa.Column("message_id", sa.String(length=255), nullable=False),
        sa.Column("internet_message_id", sa.String(length=512), nullable=True),
        sa.Column("subject", sa.String(length=1024), nullable=True),
        sa.Column("sender_name", sa.String(length=255), nullable=True),
        sa.Column("sender_email", sa.String(length=255), nullable=True),
        sa.Column("received_at", sa.String(length=64), nullable=True),
        sa.Column("sent_at", sa.String(length=64), nullable=True),
        sa.Column("body_preview", sa.Text(), nullable=True),
        sa.Column("signature_text", sa.Text(), nullable=True),
        sa.Column("classification_type", sa.String(length=64), nullable=False, server_default="sonstiges"),
        sa.Column("entity_kind", sa.String(length=32), nullable=False, server_default="unknown"),
        sa.Column("prematch_entity_id", sa.String(length=64), nullable=True),
        sa.Column("prematch_label", sa.String(length=255), nullable=True),
        sa.Column("prematch_confidence", sa.Float(), nullable=True),
        sa.Column("prematch_reason", sa.Text(), nullable=True),
        sa.Column("matching_status", sa.String(length=32), nullable=False, server_default="needs_review"),
        sa.Column("has_attachments", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("attachment_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("mailbox", "message_id", name="uq_mail_stage_items_mailbox_message"),
    )
    op.create_index("ix_mail_stage_items_mailbox", "mail_stage_items", ["mailbox"], unique=False)
    op.create_index("ix_mail_stage_items_sender_email", "mail_stage_items", ["sender_email"], unique=False)
    op.create_index(
        "ix_mail_stage_items_classification_type",
        "mail_stage_items",
        ["classification_type"],
        unique=False,
    )
    op.create_index("ix_mail_stage_items_entity_kind", "mail_stage_items", ["entity_kind"], unique=False)
    op.create_index(
        "ix_mail_stage_items_matching_status",
        "mail_stage_items",
        ["matching_status"],
        unique=False,
    )

    op.create_table(
        "mail_stage_attachments",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("mail_stage_item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mail_stage_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("attachment_name", sa.String(length=512), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("file_hash", sa.String(length=64), nullable=False),
        sa.Column("storage_path", sa.String(length=1024), nullable=False),
        sa.Column("ocr_text", sa.Text(), nullable=True),
        sa.Column("existing_document_id", sa.String(length=64), nullable=True),
        sa.Column("is_duplicate", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("mail_stage_item_id", "file_hash", name="uq_mail_stage_attachment_hash_per_item"),
    )
    op.create_index("ix_mail_stage_attachments_mail_stage_item_id", "mail_stage_attachments", ["mail_stage_item_id"], unique=False)
    op.create_index("ix_mail_stage_attachments_file_hash", "mail_stage_attachments", ["file_hash"], unique=False)
    op.create_index(
        "ix_mail_stage_attachments_existing_document_id",
        "mail_stage_attachments",
        ["existing_document_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_mail_stage_attachments_existing_document_id", table_name="mail_stage_attachments")
    op.drop_index("ix_mail_stage_attachments_file_hash", table_name="mail_stage_attachments")
    op.drop_index("ix_mail_stage_attachments_mail_stage_item_id", table_name="mail_stage_attachments")
    op.drop_table("mail_stage_attachments")

    op.drop_index("ix_mail_stage_items_matching_status", table_name="mail_stage_items")
    op.drop_index("ix_mail_stage_items_entity_kind", table_name="mail_stage_items")
    op.drop_index("ix_mail_stage_items_classification_type", table_name="mail_stage_items")
    op.drop_index("ix_mail_stage_items_sender_email", table_name="mail_stage_items")
    op.drop_index("ix_mail_stage_items_mailbox", table_name="mail_stage_items")
    op.drop_table("mail_stage_items")
