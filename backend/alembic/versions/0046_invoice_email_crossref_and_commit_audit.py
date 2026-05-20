"""Invoice email cross-reference + mail_commit_audit table.

Revision ID: 0046_invoice_email_crossref
Revises: 0045_abwesenheit_suppliers
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


revision: str = "0046_invoice_email_crossref"
down_revision: Union[str, Sequence[str], None] = "0045_abwesenheit_suppliers"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, col: str) -> bool:
    bind = op.get_bind()
    insp = inspect(bind)
    return any(c.get("name") == col for c in insp.get_columns(table))


def _has_table(table: str) -> bool:
    bind = op.get_bind()
    insp = inspect(bind)
    return table in insp.get_table_names()


def upgrade() -> None:
    if not _has_column("documents_invoices", "source_email_id"):
        op.add_column(
            "documents_invoices",
            sa.Column("source_email_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_foreign_key(
            "fk_documents_invoices_source_email_id",
            "documents_invoices",
            "documents_emails",
            ["source_email_id"],
            ["id"],
            ondelete="SET NULL",
        )
        op.create_index(
            "ix_documents_invoices_source_email_id",
            "documents_invoices",
            ["source_email_id"],
            unique=False,
        )

    if not _has_column("documents_invoices", "mailbox"):
        op.add_column("documents_invoices", sa.Column("mailbox", sa.String(length=255), nullable=True))
        op.create_index("ix_documents_invoices_mailbox", "documents_invoices", ["mailbox"], unique=False)

    if not _has_column("documents_invoices", "message_id_o365"):
        op.add_column("documents_invoices", sa.Column("message_id_o365", sa.String(length=255), nullable=True))
        op.create_index(
            "ix_documents_invoices_message_id_o365",
            "documents_invoices",
            ["message_id_o365"],
            unique=False,
        )

    try:
        op.create_index(
            "ix_documents_invoices_mailbox_message",
            "documents_invoices",
            ["mailbox", "message_id_o365"],
            unique=False,
        )
    except Exception:
        pass

    if not _has_table("mail_commit_audit"):
        op.create_table(
            "mail_commit_audit",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("committed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("mailbox", sa.String(length=255), nullable=False),
            sa.Column("message_id_o365", sa.String(length=255), nullable=False),
            sa.Column("internet_message_id", sa.String(length=512), nullable=True),
            sa.Column("email_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("invoice_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column("attachment_hashes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column("classification_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column("file_paths", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_mail_commit_audit_committed_at", "mail_commit_audit", ["committed_at"], unique=False)
        op.create_index("ix_mail_commit_audit_mailbox", "mail_commit_audit", ["mailbox"], unique=False)
        op.create_index(
            "ix_mail_commit_audit_message_id_o365",
            "mail_commit_audit",
            ["message_id_o365"],
            unique=False,
        )
        op.create_index("ix_mail_commit_audit_email_id", "mail_commit_audit", ["email_id"], unique=False)


def downgrade() -> None:
    if _has_table("mail_commit_audit"):
        op.drop_table("mail_commit_audit")
    try:
        op.drop_index("ix_documents_invoices_mailbox_message", table_name="documents_invoices")
    except Exception:
        pass
    for col in ("message_id_o365", "mailbox", "source_email_id"):
        if _has_column("documents_invoices", col):
            if col == "source_email_id":
                try:
                    op.drop_constraint("fk_documents_invoices_source_email_id", "documents_invoices", type_="foreignkey")
                except Exception:
                    pass
                try:
                    op.drop_index("ix_documents_invoices_source_email_id", table_name="documents_invoices")
                except Exception:
                    pass
            op.drop_column("documents_invoices", col)
