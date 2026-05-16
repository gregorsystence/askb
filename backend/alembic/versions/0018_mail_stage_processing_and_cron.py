"""Add mail stage processing fields and mailbox cron state.

Revision ID: 0018_mail_stage_proc_cron
Revises: 0017_stage_action_events
Create Date: 2026-05-14
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0018_mail_stage_proc_cron"
down_revision: Union[str, Sequence[str], None] = "0017_stage_action_events"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("mail_stage_items", sa.Column("matching_score", sa.Float(), nullable=True))
    op.add_column("mail_stage_items", sa.Column("matching_quality", sa.String(length=16), nullable=True))
    op.add_column("mail_stage_items", sa.Column("matching_reasons", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column(
        "mail_stage_items",
        sa.Column("processing_state", sa.String(length=24), nullable=False, server_default="staged"),
    )
    op.add_column("mail_stage_items", sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_mail_stage_items_matching_quality", "mail_stage_items", ["matching_quality"], unique=False)
    op.create_index("ix_mail_stage_items_processing_state", "mail_stage_items", ["processing_state"], unique=False)

    op.add_column(
        "mail_stage_attachments",
        sa.Column("ocr_status", sa.String(length=24), nullable=False, server_default="queued"),
    )
    op.add_column(
        "mail_stage_attachments",
        sa.Column("text_is_empty", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column("mail_stage_attachments", sa.Column("extracted_features", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("mail_stage_attachments", sa.Column("extracted_classification", sa.String(length=64), nullable=True))
    op.create_index("ix_mail_stage_attachments_ocr_status", "mail_stage_attachments", ["ocr_status"], unique=False)

    op.create_table(
        "mail_stage_mailbox_states",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("mailbox", sa.String(length=255), nullable=False),
        sa.Column("cron_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("cron_interval_minutes", sa.Integer(), nullable=False, server_default=sa.text("15")),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lock_owner", sa.String(length=128), nullable=True),
        sa.Column("lock_acquired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_received_at", sa.String(length=64), nullable=True),
        sa.Column("last_run_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_status", sa.String(length=24), nullable=True),
        sa.Column("last_run_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("mailbox", name="uq_mail_stage_mailbox_states_mailbox"),
    )
    op.create_index("ix_mail_stage_mailbox_states_mailbox", "mail_stage_mailbox_states", ["mailbox"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_mail_stage_mailbox_states_mailbox", table_name="mail_stage_mailbox_states")
    op.drop_table("mail_stage_mailbox_states")

    op.drop_index("ix_mail_stage_attachments_ocr_status", table_name="mail_stage_attachments")
    op.drop_column("mail_stage_attachments", "extracted_classification")
    op.drop_column("mail_stage_attachments", "extracted_features")
    op.drop_column("mail_stage_attachments", "text_is_empty")
    op.drop_column("mail_stage_attachments", "ocr_status")

    op.drop_index("ix_mail_stage_items_processing_state", table_name="mail_stage_items")
    op.drop_index("ix_mail_stage_items_matching_quality", table_name="mail_stage_items")
    op.drop_column("mail_stage_items", "committed_at")
    op.drop_column("mail_stage_items", "processing_state")
    op.drop_column("mail_stage_items", "matching_reasons")
    op.drop_column("mail_stage_items", "matching_quality")
    op.drop_column("mail_stage_items", "matching_score")
