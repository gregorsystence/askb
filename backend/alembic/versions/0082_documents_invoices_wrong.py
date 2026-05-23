"""Create documents_invoices_wrong mirror table + storage routing.

Revision ID: 0082_documents_invoices_wrong
Revises: 0081_documents_invoices_invoice_correct
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0082_documents_invoices_wrong"
down_revision: Union[str, Sequence[str], None] = "0081_documents_invoices_invoice_correct"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("CREATE TABLE documents_invoices_wrong (LIKE documents_invoices INCLUDING DEFAULTS INCLUDING IDENTITY)"))
    conn.execute(sa.text("ALTER TABLE documents_invoices_wrong ALTER COLUMN storage_data_table SET DEFAULT 'documents_invoices_wrong'"))
    conn.execute(sa.text("ALTER TABLE documents_invoices_wrong ALTER COLUMN invoice_correct SET DEFAULT false"))
    op.create_index("ix_documents_invoices_wrong_document_id", "documents_invoices_wrong", ["document_id"], unique=False)
    op.create_index("ix_documents_invoices_wrong_content_hash", "documents_invoices_wrong", ["content_hash"], unique=False)
    op.create_index("ix_documents_invoices_wrong_invoice_nr", "documents_invoices_wrong", ["invoice_nr"], unique=False)
    op.create_index("ix_documents_invoices_wrong_sender_type", "documents_invoices_wrong", ["sender_type"], unique=False)
    op.create_index("ix_documents_invoices_wrong_sender_reference_id", "documents_invoices_wrong", ["sender_reference_id"], unique=False)
    op.create_index("ix_documents_invoices_wrong_invoice_correct", "documents_invoices_wrong", ["invoice_correct"], unique=False)
    op.create_index("ix_documents_invoices_wrong_source_stage_item_id", "documents_invoices_wrong", ["source_stage_item_id"], unique=False)
    op.create_index("ix_documents_invoices_wrong_source_email_id", "documents_invoices_wrong", ["source_email_id"], unique=False)
    op.create_index("ix_documents_invoices_wrong_mailbox_message", "documents_invoices_wrong", ["mailbox", "message_id_o365"], unique=False)

    conn.execute(
        sa.text(
            """
            INSERT INTO storage_paths (logical_name, document_type_code, local_path_template, bucket, sharepoint_url)
            VALUES (
                'invoice_wrong_archive',
                'subcontractor_invoice',
                '{datastore_parent}/rechnungseingang/wrong/',
                NULL,
                NULL
            )
            ON CONFLICT (logical_name) DO NOTHING
            """
        )
    )


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("DELETE FROM storage_paths WHERE logical_name = 'invoice_wrong_archive'"))
    op.drop_table("documents_invoices_wrong")
