"""Add invoice policy text columns and learning memory.

Revision ID: 0036_invoice_policy_learning
Revises: 0035_invoice_vat_percent
Create Date: 2026-05-17
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0036_invoice_policy_learning"
down_revision: Union[str, Sequence[str], None] = "0035_invoice_vat_percent"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("documents_invoices", sa.Column("invoices_text_original", sa.Text(), nullable=True))
    op.add_column("documents_invoices", sa.Column("invoice_text_german", sa.Text(), nullable=True))
    op.add_column("documents_invoices", sa.Column("policy_contract", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("documents_invoices", sa.Column("policy_decision_version", sa.String(length=48), nullable=True))

    op.create_table(
        "invoice_learning_memory",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("sender_type", sa.String(length=32), nullable=True),
        sa.Column("sender_reference_id", sa.String(length=64), nullable=True),
        sa.Column("sender_email", sa.String(length=255), nullable=True),
        sa.Column("text_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("structure_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("source_kind", sa.String(length=24), nullable=False, server_default=sa.text("'auto'")),
        sa.Column("confidence_score", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("accepted_fields", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("rejected_fields", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("corrected_fields", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "sender_type",
            "sender_reference_id",
            "text_fingerprint",
            name="uq_invoice_learning_memory_sender_fingerprint",
        ),
    )
    op.create_index("ix_invoice_learning_memory_sender_type", "invoice_learning_memory", ["sender_type"], unique=False)
    op.create_index(
        "ix_invoice_learning_memory_sender_reference_id",
        "invoice_learning_memory",
        ["sender_reference_id"],
        unique=False,
    )
    op.create_index("ix_invoice_learning_memory_sender_email", "invoice_learning_memory", ["sender_email"], unique=False)
    op.create_index(
        "ix_invoice_learning_memory_text_fingerprint",
        "invoice_learning_memory",
        ["text_fingerprint"],
        unique=False,
    )
    op.create_index(
        "ix_invoice_learning_memory_structure_fingerprint",
        "invoice_learning_memory",
        ["structure_fingerprint"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_invoice_learning_memory_structure_fingerprint", table_name="invoice_learning_memory")
    op.drop_index("ix_invoice_learning_memory_text_fingerprint", table_name="invoice_learning_memory")
    op.drop_index("ix_invoice_learning_memory_sender_email", table_name="invoice_learning_memory")
    op.drop_index("ix_invoice_learning_memory_sender_reference_id", table_name="invoice_learning_memory")
    op.drop_index("ix_invoice_learning_memory_sender_type", table_name="invoice_learning_memory")
    op.drop_table("invoice_learning_memory")
    op.drop_column("documents_invoices", "policy_decision_version")
    op.drop_column("documents_invoices", "policy_contract")
    op.drop_column("documents_invoices", "invoice_text_german")
    op.drop_column("documents_invoices", "invoices_text_original")

