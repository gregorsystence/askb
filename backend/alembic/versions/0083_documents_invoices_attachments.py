"""Create documents_invoices_attachments + invoice_attachment doc type.

Revision ID: 0083_documents_invoices_attachments
Revises: 0082_documents_invoices_wrong
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0083_documents_invoices_attachments"
down_revision: Union[str, Sequence[str], None] = "0082_documents_invoices_wrong"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    with op.get_context().autocommit_block():
        conn.execute(sa.text("ALTER TYPE document_type_code ADD VALUE IF NOT EXISTS 'invoice_attachment'"))

    op.create_table(
        "documents_invoices_attachments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("documents_invoices.id", ondelete="SET NULL"), nullable=True),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("storage_data_table", sa.String(length=64), nullable=False, server_default="documents_invoices_attachments"),
        sa.Column("file_path", sa.String(length=1024), nullable=True),
        sa.Column("original_filename", sa.String(length=512), nullable=True),
        sa.Column("new_filename", sa.String(length=512), nullable=True),
        sa.Column("mime_type", sa.String(length=128), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("source_file_path", sa.String(length=1024), nullable=True),
        sa.Column("source_original_filename", sa.String(length=512), nullable=True),
        sa.Column("source_mime_type", sa.String(length=128), nullable=True),
        sa.Column("invoice_nr", sa.String(length=128), nullable=True),
        sa.Column("bestellnummer", sa.String(length=128), nullable=True),
        sa.Column("projektnummer", sa.String(length=128), nullable=True),
        sa.Column("kostenart", sa.String(length=64), nullable=True),
        sa.Column("value_net_euro", sa.Numeric(12, 2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="EUR"),
        sa.Column("line_items", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("ocr_text", sa.Text(), nullable=True),
        sa.Column("invoice_text_german", sa.Text(), nullable=True),
        sa.Column("classification_status", sa.String(length=32), nullable=False, server_default="not_finalized"),
        sa.Column("source_stage_attachment_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source_stage_item_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source_email_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("documents_emails.id", ondelete="SET NULL"), nullable=True),
        sa.Column("mailbox", sa.String(length=255), nullable=True),
        sa.Column("message_id_o365", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_documents_invoices_attachments_invoice_id", "documents_invoices_attachments", ["invoice_id"])
    op.create_index("ix_documents_invoices_attachments_document_id", "documents_invoices_attachments", ["document_id"])
    op.create_index("ix_documents_invoices_attachments_content_hash", "documents_invoices_attachments", ["content_hash"])
    op.create_index("ix_documents_invoices_attachments_invoice_nr", "documents_invoices_attachments", ["invoice_nr"])
    op.create_index("ix_documents_invoices_attachments_bestellnummer", "documents_invoices_attachments", ["bestellnummer"])
    op.create_index("ix_documents_invoices_attachments_projektnummer", "documents_invoices_attachments", ["projektnummer"])
    op.create_index("ix_documents_invoices_attachments_source_stage_attachment_id", "documents_invoices_attachments", ["source_stage_attachment_id"])
    op.create_index("ix_documents_invoices_attachments_source_stage_item_id", "documents_invoices_attachments", ["source_stage_item_id"])
    op.create_index("ix_documents_invoices_attachments_source_email_id", "documents_invoices_attachments", ["source_email_id"])
    op.create_index("ix_documents_invoices_attachments_mailbox_message", "documents_invoices_attachments", ["mailbox", "message_id_o365"])

    conn.execute(
        sa.text(
            """
            INSERT INTO document_types
                (id, code, label_de, file_format, storage_data_table, storage_target_table, allowed_entity_kinds, has_expiry, is_mandatory_default, created_at, updated_at)
            SELECT gen_random_uuid(), 'invoice_attachment', 'Rechnungsanhang', 'PDF', 'documents_invoices_attachments', 'documents_invoices_attachments', ARRAY['mandant','kunde']::varchar[], false, false, now(), now()
            WHERE NOT EXISTS (
                SELECT 1 FROM document_types WHERE code = 'invoice_attachment' AND deleted_at IS NULL
            )
            """
        )
    )


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("UPDATE document_types SET deleted_at = now() WHERE code = 'invoice_attachment' AND deleted_at IS NULL"))
    op.drop_table("documents_invoices_attachments")
