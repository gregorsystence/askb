"""Add storage_target_table to document_types.

Revision ID: 0028_doc_types_storage_target
Revises: 0027_bank_statement_doc_type
Create Date: 2026-05-17
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0028_doc_types_storage_target"
down_revision: Union[str, Sequence[str], None] = "0027_bank_statement_doc_type"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "document_types",
        sa.Column(
            "storage_target_table",
            sa.String(length=64),
            nullable=False,
            server_default="documents",
        ),
    )
    op.execute(
        sa.text(
            """
            UPDATE document_types
            SET storage_target_table = 'documents_invoices'
            WHERE code::text IN ('subcontractor_invoice', 'supplier_invoice')
            """
        )
    )
    op.alter_column("document_types", "storage_target_table", server_default=None)


def downgrade() -> None:
    op.drop_column("document_types", "storage_target_table")

