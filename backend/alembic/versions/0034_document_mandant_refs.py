"""Add mandant refs to invoice and email projections.

Revision ID: 0034_document_mandant_refs
Revises: 0033_suppliers_structured_fields
Create Date: 2026-05-17
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0034_document_mandant_refs"
down_revision: Union[str, Sequence[str], None] = "0033_suppliers_structured_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("documents_invoices", sa.Column("mandant_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("documents_invoices", sa.Column("mandant_contact_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_index(op.f("ix_documents_invoices_mandant_id"), "documents_invoices", ["mandant_id"], unique=False)
    op.create_index(op.f("ix_documents_invoices_mandant_contact_id"), "documents_invoices", ["mandant_contact_id"], unique=False)

    op.add_column("documents_emails", sa.Column("mandant_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("documents_emails", sa.Column("mandant_contact_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_index(op.f("ix_documents_emails_mandant_id"), "documents_emails", ["mandant_id"], unique=False)
    op.create_index(op.f("ix_documents_emails_mandant_contact_id"), "documents_emails", ["mandant_contact_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_documents_emails_mandant_contact_id"), table_name="documents_emails")
    op.drop_index(op.f("ix_documents_emails_mandant_id"), table_name="documents_emails")
    op.drop_column("documents_emails", "mandant_contact_id")
    op.drop_column("documents_emails", "mandant_id")

    op.drop_index(op.f("ix_documents_invoices_mandant_contact_id"), table_name="documents_invoices")
    op.drop_index(op.f("ix_documents_invoices_mandant_id"), table_name="documents_invoices")
    op.drop_column("documents_invoices", "mandant_contact_id")
    op.drop_column("documents_invoices", "mandant_id")

