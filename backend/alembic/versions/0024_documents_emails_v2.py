"""Add mailbox V2 tables for thread/folder-based mailbox views.

Revision ID: 0024_documents_emails_v2
Revises: 0023_document_types_file_format
Create Date: 2026-05-16
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0024_documents_emails_v2"
down_revision: Union[str, Sequence[str], None] = "0023_document_types_file_format"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "documents_emails",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("mailbox", sa.String(length=255), nullable=False),
        sa.Column("message_id_o365", sa.String(length=255), nullable=False),
        sa.Column("internet_message_id", sa.String(length=512), nullable=True),
        sa.Column("conversation_id", sa.String(length=255), nullable=True),
        sa.Column("thread_key", sa.String(length=255), nullable=True),
        sa.Column("folder_id_o365", sa.String(length=255), nullable=True),
        sa.Column("folder_path", sa.String(length=1024), nullable=True),
        sa.Column("direction", sa.String(length=16), nullable=True),
        sa.Column("sender_email", sa.String(length=255), nullable=True),
        sa.Column("sender_name", sa.String(length=255), nullable=True),
        sa.Column("subject", sa.String(length=1024), nullable=True),
        sa.Column("subject_normalized", sa.String(length=1024), nullable=True),
        sa.Column("body_text", sa.Text(), nullable=True),
        sa.Column("message_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("has_attachments", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("classification_type", sa.String(length=64), nullable=True),
        sa.Column("entity_kind", sa.String(length=32), nullable=True),
        sa.Column("matching_score", sa.Float(), nullable=True),
        sa.Column("processing_state", sa.String(length=24), nullable=False, server_default="committed"),
        sa.Column("classification_snapshot_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("source_storage_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("mailbox", "message_id_o365", name="uq_documents_emails_mailbox_message"),
    )
    op.create_index("ix_documents_emails_mailbox", "documents_emails", ["mailbox"], unique=False)
    op.create_index("ix_documents_emails_conversation_id", "documents_emails", ["conversation_id"], unique=False)
    op.create_index("ix_documents_emails_thread_key", "documents_emails", ["thread_key"], unique=False)
    op.create_index("ix_documents_emails_folder_id_o365", "documents_emails", ["folder_id_o365"], unique=False)
    op.create_index("ix_documents_emails_message_date", "documents_emails", ["message_date"], unique=False)
    op.create_index("ix_documents_emails_classification_type", "documents_emails", ["classification_type"], unique=False)
    op.create_index("ix_documents_emails_entity_kind", "documents_emails", ["entity_kind"], unique=False)
    op.create_index("ix_documents_emails_processing_state", "documents_emails", ["processing_state"], unique=False)
    op.create_index("ix_documents_emails_source_storage_id", "documents_emails", ["source_storage_id"], unique=False)
    op.create_index(
        "ix_documents_emails_folder_date",
        "documents_emails",
        ["folder_id_o365", "message_date"],
        unique=False,
    )

    op.create_table(
        "documents_email_folders",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("mailbox", sa.String(length=255), nullable=False),
        sa.Column("folder_id_o365", sa.String(length=255), nullable=False),
        sa.Column("parent_folder_id_o365", sa.String(length=255), nullable=True),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column("relative_path", sa.String(length=1024), nullable=False),
        sa.Column("depth", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_selectable", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("message_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("latest_message_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("mailbox", "folder_id_o365", name="uq_documents_email_folders_mailbox_folder"),
    )
    op.create_index("ix_documents_email_folders_mailbox", "documents_email_folders", ["mailbox"], unique=False)
    op.create_index("ix_documents_email_folders_parent_folder_id_o365", "documents_email_folders", ["parent_folder_id_o365"], unique=False)
    op.create_index(
        "ix_documents_email_folders_mailbox_path",
        "documents_email_folders",
        ["mailbox", "relative_path"],
        unique=False,
    )

    op.create_table(
        "documents_email_recipients",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("email_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("recipient_type", sa.String(length=8), nullable=False),
        sa.Column("recipient_email", sa.String(length=255), nullable=False),
        sa.Column("recipient_name", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["email_id"], ["documents_emails.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_documents_email_recipients_email_id", "documents_email_recipients", ["email_id"], unique=False)
    op.create_index("ix_documents_email_recipients_recipient_email", "documents_email_recipients", ["recipient_email"], unique=False)
    op.create_index(
        "ix_documents_email_recipients_email_type",
        "documents_email_recipients",
        ["email_id", "recipient_type"],
        unique=False,
    )

    op.create_table(
        "documents_email_attachments",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("email_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("attachment_name", sa.String(length=512), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("file_hash", sa.String(length=64), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["email_id"], ["documents_emails.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("email_id", "file_hash", name="uq_documents_email_attachment_hash_per_mail"),
    )
    op.create_index("ix_documents_email_attachments_email_id", "documents_email_attachments", ["email_id"], unique=False)
    op.create_index("ix_documents_email_attachments_file_hash", "documents_email_attachments", ["file_hash"], unique=False)
    op.create_index("ix_documents_email_attachments_document_id", "documents_email_attachments", ["document_id"], unique=False)

    op.create_table(
        "documents_email_matches",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("email_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("entity_id", sa.String(length=64), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["email_id"], ["documents_emails.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_documents_email_matches_email_id", "documents_email_matches", ["email_id"], unique=False)
    op.create_index("ix_documents_email_matches_entity_type", "documents_email_matches", ["entity_type"], unique=False)
    op.create_index("ix_documents_email_matches_entity_id", "documents_email_matches", ["entity_id"], unique=False)
    op.create_index("ix_documents_email_matches_is_primary", "documents_email_matches", ["is_primary"], unique=False)
    op.create_index(
        "ix_documents_email_matches_entity_lookup",
        "documents_email_matches",
        ["entity_type", "entity_id"],
        unique=False,
    )

    op.create_table(
        "documents_email_threads",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("mailbox", sa.String(length=255), nullable=False),
        sa.Column("thread_key", sa.String(length=255), nullable=False),
        sa.Column("subject_normalized", sa.String(length=1024), nullable=True),
        sa.Column("last_message_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("message_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("participants_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("mailbox", "thread_key", name="uq_documents_email_threads_mailbox_key"),
    )
    op.create_index("ix_documents_email_threads_mailbox", "documents_email_threads", ["mailbox"], unique=False)
    op.create_index("ix_documents_email_threads_last_message_date", "documents_email_threads", ["last_message_date"], unique=False)

    op.execute(
        sa.text(
            """
            INSERT INTO documents_emails (
                mailbox,
                message_id_o365,
                internet_message_id,
                conversation_id,
                thread_key,
                folder_id_o365,
                folder_path,
                direction,
                sender_email,
                sender_name,
                subject,
                subject_normalized,
                body_text,
                message_date,
                has_attachments,
                classification_type,
                entity_kind,
                matching_score,
                processing_state,
                classification_snapshot_json,
                source_storage_id,
                created_at,
                updated_at
            )
            SELECT
                ms.message_mailbox,
                ms.message_id_o365,
                ms.internet_message_id,
                NULL,
                COALESCE(NULLIF(ms.internet_message_id, ''), ms.message_id_o365),
                'legacy:' || md5(ms.message_mailbox || ':' || COALESCE(ms.message_folder, '')),
                ms.message_folder,
                CASE
                    WHEN lower(COALESCE(ms.message_mailbox, '')) = lower(COALESCE(ms.message_sender_email, '')) THEN 'sent'
                    ELSE 'received'
                END,
                ms.message_sender_email,
                ms.message_sender_name,
                ms.message_subject,
                lower(trim(COALESCE(ms.message_subject, ''))),
                ms.message_text,
                COALESCE(ms.committed_at, ms.created_at),
                COALESCE((jsonb_array_length(COALESCE(ms.message_attachments_json, '[]'::jsonb)) > 0), false),
                ms.classification_type,
                ms.entity_kind,
                ms.matching_score,
                ms.processing_state,
                jsonb_build_object(
                    'matching_reasons', ms.matching_reasons_json,
                    'source', 'mail_storage_migration'
                ),
                ms.id,
                ms.created_at,
                ms.updated_at
            FROM mail_storage ms
            WHERE ms.deleted_at IS NULL
              AND ms.processing_state IN ('matched_confirmed', 'committed')
            ON CONFLICT (mailbox, message_id_o365) DO NOTHING
            """
        )
    )

    op.execute(
        sa.text(
            """
            INSERT INTO documents_email_folders (
                mailbox,
                folder_id_o365,
                parent_folder_id_o365,
                display_name,
                relative_path,
                depth,
                is_selectable,
                message_count,
                latest_message_date
            )
            SELECT
                de.mailbox,
                de.folder_id_o365,
                NULL,
                COALESCE(NULLIF(split_part(de.folder_path, '/', array_length(regexp_split_to_array(de.folder_path, '/'), 1)), ''), 'Inbox'),
                COALESCE(NULLIF(de.folder_path, ''), 'Inbox'),
                GREATEST(array_length(regexp_split_to_array(COALESCE(NULLIF(de.folder_path, ''), 'Inbox'), '/'), 1) - 1, 0),
                true,
                COUNT(*)::int,
                MAX(de.message_date)
            FROM documents_emails de
            WHERE de.deleted_at IS NULL
            GROUP BY de.mailbox, de.folder_id_o365, de.folder_path
            ON CONFLICT (mailbox, folder_id_o365) DO UPDATE SET
                message_count = EXCLUDED.message_count,
                latest_message_date = EXCLUDED.latest_message_date
            """
        )
    )

    op.execute(
        sa.text(
            """
            INSERT INTO documents_email_threads (
                mailbox,
                thread_key,
                subject_normalized,
                last_message_date,
                message_count,
                participants_json
            )
            SELECT
                de.mailbox,
                de.thread_key,
                min(de.subject_normalized),
                max(de.message_date),
                count(*)::int,
                jsonb_build_object(
                    'senders', jsonb_agg(DISTINCT de.sender_email) FILTER (WHERE de.sender_email IS NOT NULL)
                )
            FROM documents_emails de
            WHERE de.deleted_at IS NULL
              AND de.thread_key IS NOT NULL
            GROUP BY de.mailbox, de.thread_key
            ON CONFLICT (mailbox, thread_key) DO UPDATE SET
                last_message_date = EXCLUDED.last_message_date,
                message_count = EXCLUDED.message_count,
                participants_json = EXCLUDED.participants_json
            """
        )
    )

    op.execute(
        sa.text(
            """
            INSERT INTO documents_email_attachments (
                email_id,
                attachment_name,
                mime_type,
                size_bytes,
                file_hash,
                document_id
            )
            SELECT
                de.id,
                msa.attachment_name,
                msa.mime_type,
                msa.size_bytes,
                msa.file_hash,
                CASE
                    WHEN msa.existing_document_id ~ '^[0-9a-fA-F-]{36}$' THEN msa.existing_document_id::uuid
                    ELSE NULL
                END
            FROM mail_storage_attachments msa
            JOIN documents_emails de ON de.source_storage_id = msa.mail_storage_id
            WHERE msa.deleted_at IS NULL
            ON CONFLICT (email_id, file_hash) DO NOTHING
            """
        )
    )


def downgrade() -> None:
    op.drop_index("ix_documents_email_threads_last_message_date", table_name="documents_email_threads")
    op.drop_index("ix_documents_email_threads_mailbox", table_name="documents_email_threads")
    op.drop_table("documents_email_threads")

    op.drop_index("ix_documents_email_matches_entity_lookup", table_name="documents_email_matches")
    op.drop_index("ix_documents_email_matches_is_primary", table_name="documents_email_matches")
    op.drop_index("ix_documents_email_matches_entity_id", table_name="documents_email_matches")
    op.drop_index("ix_documents_email_matches_entity_type", table_name="documents_email_matches")
    op.drop_index("ix_documents_email_matches_email_id", table_name="documents_email_matches")
    op.drop_table("documents_email_matches")

    op.drop_index("ix_documents_email_attachments_document_id", table_name="documents_email_attachments")
    op.drop_index("ix_documents_email_attachments_file_hash", table_name="documents_email_attachments")
    op.drop_index("ix_documents_email_attachments_email_id", table_name="documents_email_attachments")
    op.drop_table("documents_email_attachments")

    op.drop_index("ix_documents_email_recipients_email_type", table_name="documents_email_recipients")
    op.drop_index("ix_documents_email_recipients_recipient_email", table_name="documents_email_recipients")
    op.drop_index("ix_documents_email_recipients_email_id", table_name="documents_email_recipients")
    op.drop_table("documents_email_recipients")

    op.drop_index("ix_documents_email_folders_mailbox_path", table_name="documents_email_folders")
    op.drop_index("ix_documents_email_folders_parent_folder_id_o365", table_name="documents_email_folders")
    op.drop_index("ix_documents_email_folders_mailbox", table_name="documents_email_folders")
    op.drop_table("documents_email_folders")

    op.drop_index("ix_documents_emails_folder_date", table_name="documents_emails")
    op.drop_index("ix_documents_emails_source_storage_id", table_name="documents_emails")
    op.drop_index("ix_documents_emails_processing_state", table_name="documents_emails")
    op.drop_index("ix_documents_emails_entity_kind", table_name="documents_emails")
    op.drop_index("ix_documents_emails_classification_type", table_name="documents_emails")
    op.drop_index("ix_documents_emails_message_date", table_name="documents_emails")
    op.drop_index("ix_documents_emails_folder_id_o365", table_name="documents_emails")
    op.drop_index("ix_documents_emails_thread_key", table_name="documents_emails")
    op.drop_index("ix_documents_emails_conversation_id", table_name="documents_emails")
    op.drop_index("ix_documents_emails_mailbox", table_name="documents_emails")
    op.drop_table("documents_emails")
