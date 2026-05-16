"""Add mail stage runs and folder context fields.

Revision ID: 0016_mail_stage_runs_ctx
Revises: 0015_mail_stage1_tables
Create Date: 2026-05-14
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0016_mail_stage_runs_ctx"
down_revision: Union[str, Sequence[str], None] = "0015_mail_stage1_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "mail_stage_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("mailbox", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="queued"),
        sa.Column("mode", sa.String(length=24), nullable=False, server_default="full"),
        sa.Column("next_link", sa.Text(), nullable=True),
        sa.Column("current_folder_id", sa.String(length=255), nullable=True),
        sa.Column("current_folder_name", sa.String(length=255), nullable=True),
        sa.Column("total_folders", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("processed_folders", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("total_messages_seen", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("total_messages_with_attachments", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("total_inserted", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("total_already_present", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("total_failed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_message_received_at", sa.String(length=64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_mail_stage_runs_mailbox", "mail_stage_runs", ["mailbox"], unique=False)
    op.create_index("ix_mail_stage_runs_status", "mail_stage_runs", ["status"], unique=False)
    op.create_index(
        "ix_mail_stage_runs_status_created",
        "mail_stage_runs",
        ["status", "created_at"],
        unique=False,
    )

    op.add_column("mail_stage_items", sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("mail_stage_items", sa.Column("source_folder_id", sa.String(length=255), nullable=True))
    op.add_column("mail_stage_items", sa.Column("source_folder_name", sa.String(length=255), nullable=True))
    op.add_column("mail_stage_items", sa.Column("source_folder_path", sa.String(length=1024), nullable=True))
    op.add_column("mail_stage_items", sa.Column("graph_parent_folder_id", sa.String(length=255), nullable=True))
    op.create_index("ix_mail_stage_items_run_id", "mail_stage_items", ["run_id"], unique=False)
    op.create_index("ix_mail_stage_items_source_folder_id", "mail_stage_items", ["source_folder_id"], unique=False)
    op.create_index("ix_mail_stage_items_source_folder_name", "mail_stage_items", ["source_folder_name"], unique=False)
    op.create_foreign_key(
        "fk_mail_stage_items_run_id_mail_stage_runs",
        "mail_stage_items",
        "mail_stage_runs",
        ["run_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_mail_stage_items_run_id_mail_stage_runs", "mail_stage_items", type_="foreignkey")
    op.drop_index("ix_mail_stage_items_source_folder_name", table_name="mail_stage_items")
    op.drop_index("ix_mail_stage_items_source_folder_id", table_name="mail_stage_items")
    op.drop_index("ix_mail_stage_items_run_id", table_name="mail_stage_items")
    op.drop_column("mail_stage_items", "graph_parent_folder_id")
    op.drop_column("mail_stage_items", "source_folder_path")
    op.drop_column("mail_stage_items", "source_folder_name")
    op.drop_column("mail_stage_items", "source_folder_id")
    op.drop_column("mail_stage_items", "run_id")

    op.drop_index("ix_mail_stage_runs_status_created", table_name="mail_stage_runs")
    op.drop_index("ix_mail_stage_runs_status", table_name="mail_stage_runs")
    op.drop_index("ix_mail_stage_runs_mailbox", table_name="mail_stage_runs")
    op.drop_table("mail_stage_runs")
