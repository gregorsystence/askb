"""Add final mail storage tables for committed classification.

Revision ID: 0019_mail_storage_tables
Revises: 0018_mail_stage_proc_cron
Create Date: 2026-05-14
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0019_mail_storage_tables"
down_revision: Union[str, Sequence[str], None] = "0018_mail_stage_proc_cron"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "mail_storage",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("id_intern", sa.String(length=128), nullable=True),
        sa.Column("message_id_o365", sa.String(length=255), nullable=False),
        sa.Column("internet_message_id", sa.String(length=512), nullable=True),
        sa.Column("message_folder", sa.String(length=255), nullable=True),
        sa.Column("message_sender_email", sa.String(length=255), nullable=True),
        sa.Column("message_sender_name", sa.String(length=255), nullable=True),
        sa.Column("message_empfaenger_email", sa.String(length=255), nullable=True),
        sa.Column("message_subject", sa.String(length=1024), nullable=True),
        sa.Column("message_text", sa.Text(), nullable=True),
        sa.Column("message_mailbox", sa.String(length=255), nullable=False),
        sa.Column("message_attachments_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("message_send_date", sa.String(length=64), nullable=True),
        sa.Column("message_received_date", sa.String(length=64), nullable=True),
        sa.Column("message_classified_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("classification_type", sa.String(length=64), nullable=True),
        sa.Column("entity_kind", sa.String(length=32), nullable=True),
        sa.Column("matching_score", sa.Float(), nullable=True),
        sa.Column("matching_quality", sa.String(length=16), nullable=True),
        sa.Column("matching_reasons_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("processing_state", sa.String(length=24), nullable=False, server_default="committed"),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_stage_item_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("message_mailbox", "message_id_o365", name="uq_mail_storage_mailbox_message"),
    )
    op.create_index("ix_mail_storage_message_mailbox", "mail_storage", ["message_mailbox"], unique=False)
    op.create_index("ix_mail_storage_classification_type", "mail_storage", ["classification_type"], unique=False)
    op.create_index("ix_mail_storage_entity_kind", "mail_storage", ["entity_kind"], unique=False)
    op.create_index("ix_mail_storage_matching_quality", "mail_storage", ["matching_quality"], unique=False)
    op.create_index("ix_mail_storage_processing_state", "mail_storage", ["processing_state"], unique=False)
    op.create_index("ix_mail_storage_source_stage_item_id", "mail_storage", ["source_stage_item_id"], unique=False)
    op.create_index("ix_mail_storage_received_date", "mail_storage", ["message_received_date"], unique=False)

    op.create_table(
        "mail_storage_attachments",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("mail_storage_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("attachment_name", sa.String(length=512), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("file_hash", sa.String(length=64), nullable=False),
        sa.Column("storage_path", sa.String(length=1024), nullable=False),
        sa.Column("ocr_text", sa.Text(), nullable=True),
        sa.Column("ocr_status", sa.String(length=24), nullable=True),
        sa.Column("text_is_empty", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("extracted_features_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("existing_document_id", sa.String(length=64), nullable=True),
        sa.Column("is_duplicate", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["mail_storage_id"], ["mail_storage.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("mail_storage_id", "file_hash", name="uq_mail_storage_attachment_hash_per_message"),
    )
    op.create_index("ix_mail_storage_attachments_mail_storage_id", "mail_storage_attachments", ["mail_storage_id"], unique=False)
    op.create_index("ix_mail_storage_attachments_file_hash", "mail_storage_attachments", ["file_hash"], unique=False)
    op.create_index("ix_mail_storage_attachments_ocr_status", "mail_storage_attachments", ["ocr_status"], unique=False)
    op.create_index("ix_mail_storage_attachments_existing_document_id", "mail_storage_attachments", ["existing_document_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_mail_storage_attachments_existing_document_id", table_name="mail_storage_attachments")
    op.drop_index("ix_mail_storage_attachments_ocr_status", table_name="mail_storage_attachments")
    op.drop_index("ix_mail_storage_attachments_file_hash", table_name="mail_storage_attachments")
    op.drop_index("ix_mail_storage_attachments_mail_storage_id", table_name="mail_storage_attachments")
    op.drop_table("mail_storage_attachments")

    op.drop_index("ix_mail_storage_received_date", table_name="mail_storage")
    op.drop_index("ix_mail_storage_source_stage_item_id", table_name="mail_storage")
    op.drop_index("ix_mail_storage_processing_state", table_name="mail_storage")
    op.drop_index("ix_mail_storage_matching_quality", table_name="mail_storage")
    op.drop_index("ix_mail_storage_entity_kind", table_name="mail_storage")
    op.drop_index("ix_mail_storage_classification_type", table_name="mail_storage")
    op.drop_index("ix_mail_storage_message_mailbox", table_name="mail_storage")
    op.drop_table("mail_storage")
