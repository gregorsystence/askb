"""Merge 0040 heads and enforce storage contract schema.

Revision ID: 0041_storage_contract_invoice
Revises: 0040_stage_exclude_buzzwords, 0040_emailnewsletter_doc_type
Create Date: 2026-05-18
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect, text


revision: str = "0041_storage_contract_invoice"
down_revision: Union[str, Sequence[str], None] = (
    "0040_stage_exclude_buzzwords",
    "0040_emailnewsletter_doc_type",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, col: str) -> bool:
    bind = op.get_bind()
    insp = inspect(bind)
    return any(c.get("name") == col for c in insp.get_columns(table))


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    if not _has_column(table, str(column.name)):
        op.add_column(table, column)


def upgrade() -> None:
    bind = op.get_bind()
    with op.get_context().autocommit_block():
        bind.execute(sa.text("ALTER TYPE document_type_code ADD VALUE IF NOT EXISTS 'emailcustomers'"))
        bind.execute(sa.text("ALTER TYPE document_type_code ADD VALUE IF NOT EXISTS 'emailsuppliers'"))
        bind.execute(sa.text("ALTER TYPE document_type_code ADD VALUE IF NOT EXISTS 'emailcontractors'"))

    _add_column_if_missing("document_types", sa.Column("storage_data_table", sa.String(length=64), nullable=True))
    bind.execute(
        text(
            """
            UPDATE document_types
            SET storage_data_table = COALESCE(storage_data_table, storage_target_table, 'documents')
            """
        )
    )

    _add_column_if_missing(
        "documents_invoices",
        sa.Column("storage_data_table", sa.String(length=64), nullable=False, server_default="documents_invoices"),
    )
    _add_column_if_missing("documents_invoices", sa.Column("file_path", sa.String(length=1024), nullable=True))
    _add_column_if_missing("documents_invoices", sa.Column("original_filename", sa.String(length=512), nullable=True))
    _add_column_if_missing("documents_invoices", sa.Column("new_filename", sa.String(length=512), nullable=True))
    _add_column_if_missing("documents_invoices", sa.Column("mime_type", sa.String(length=128), nullable=True))
    _add_column_if_missing("documents_invoices", sa.Column("size_bytes", sa.BigInteger(), nullable=True))
    _add_column_if_missing("documents_invoices", sa.Column("content_hash", sa.String(length=64), nullable=True))
    if _has_column("documents_invoices", "storage_data_table"):
        op.alter_column("documents_invoices", "storage_data_table", server_default=None)
    try:
        op.create_index(
            "ix_documents_invoices_storage_data_table",
            "documents_invoices",
            ["storage_data_table"],
            unique=False,
        )
    except Exception:
        pass
    try:
        op.create_index(
            "ix_documents_invoices_content_hash",
            "documents_invoices",
            ["content_hash"],
            unique=False,
        )
    except Exception:
        pass

    op.alter_column("documents_invoices", "document_id", existing_type=sa.UUID(), nullable=True)
    bind.execute(
        text(
            """
            UPDATE documents_invoices
            SET storage_data_table = COALESCE(storage_data_table, 'documents_invoices')
            """
        )
    )

    bind.execute(
        text(
            """
            INSERT INTO document_types
                (code, label_de, has_expiry, is_mandatory_default, created_at, updated_at, file_format, storage_target_table, storage_data_table)
            VALUES
                ('emailcustomers', 'Email Kunden', false, false, now(), now(), 'PDF', 'documents_email', 'documents_email'),
                ('emailsuppliers', 'Email Lieferanten', false, false, now(), now(), 'PDF', 'documents_email', 'documents_email'),
                ('emailcontractors', 'Email Subunternehmer', false, false, now(), now(), 'PDF', 'documents_email', 'documents_email')
            ON CONFLICT (code) DO UPDATE
            SET
                label_de = EXCLUDED.label_de,
                file_format = EXCLUDED.file_format,
                storage_target_table = EXCLUDED.storage_target_table,
                storage_data_table = EXCLUDED.storage_data_table,
                updated_at = now()
            """
        )
    )


def downgrade() -> None:
    try:
        op.drop_index("ix_documents_invoices_content_hash", table_name="documents_invoices")
    except Exception:
        pass
    try:
        op.drop_index("ix_documents_invoices_storage_data_table", table_name="documents_invoices")
    except Exception:
        pass
    if _has_column("documents_invoices", "content_hash"):
        op.drop_column("documents_invoices", "content_hash")
    if _has_column("documents_invoices", "size_bytes"):
        op.drop_column("documents_invoices", "size_bytes")
    if _has_column("documents_invoices", "mime_type"):
        op.drop_column("documents_invoices", "mime_type")
    if _has_column("documents_invoices", "new_filename"):
        op.drop_column("documents_invoices", "new_filename")
    if _has_column("documents_invoices", "original_filename"):
        op.drop_column("documents_invoices", "original_filename")
    if _has_column("documents_invoices", "file_path"):
        op.drop_column("documents_invoices", "file_path")
    if _has_column("documents_invoices", "storage_data_table"):
        op.drop_column("documents_invoices", "storage_data_table")
    op.alter_column("documents_invoices", "document_id", existing_type=sa.UUID(), nullable=False)
    if _has_column("document_types", "storage_data_table"):
        op.drop_column("document_types", "storage_data_table")
