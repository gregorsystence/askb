"""mail_to_classify work queue table.

Revision ID: 0047_mail_to_classify
Revises: 0046_invoice_email_crossref
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


revision: str = "0047_mail_to_classify"
down_revision: Union[str, Sequence[str], None] = "0046_invoice_email_crossref"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(table: str) -> bool:
    bind = op.get_bind()
    insp = inspect(bind)
    return table in insp.get_table_names()


def upgrade() -> None:
    if _has_table("mail_to_classify"):
        return
    op.create_table(
        "mail_to_classify",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("mailbox", sa.String(length=255), nullable=False),
        sa.Column("message_id_o365", sa.String(length=255), nullable=False),
        sa.Column("internet_message_id", sa.String(length=512), nullable=True),
        sa.Column("subject", sa.String(length=1024), nullable=True),
        sa.Column("sender_email", sa.String(length=255), nullable=True),
        sa.Column("sender_name", sa.String(length=255), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("has_attachments", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("source_folder_id", sa.String(length=255), nullable=True),
        sa.Column("source_folder_path", sa.String(length=1024), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("stage_item_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("known_storage_paths", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("known_attachment_hashes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("last_mailbox_scan_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["stage_item_id"], ["mail_stage_items.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("mailbox", "message_id_o365", name="uq_mail_to_classify_mailbox_message"),
    )
    op.create_index("ix_mail_to_classify_mailbox", "mail_to_classify", ["mailbox"], unique=False)
    op.create_index("ix_mail_to_classify_status", "mail_to_classify", ["status"], unique=False)
    op.create_index("ix_mail_to_classify_received_at", "mail_to_classify", ["received_at"], unique=False)
    op.create_index("ix_mail_to_classify_stage_item_id", "mail_to_classify", ["stage_item_id"], unique=False)
    op.create_index(
        "ix_mail_to_classify_status_received",
        "mail_to_classify",
        ["status", "received_at"],
        unique=False,
    )


def downgrade() -> None:
    if _has_table("mail_to_classify"):
        op.drop_table("mail_to_classify")
