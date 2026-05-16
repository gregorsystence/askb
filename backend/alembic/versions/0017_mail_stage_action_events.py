"""Add mail stage action events audit table.

Revision ID: 0017_stage_action_events
Revises: 0016_mail_stage_runs_ctx
Create Date: 2026-05-14
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0017_stage_action_events"
down_revision: Union[str, Sequence[str], None] = "0016_mail_stage_runs_ctx"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "mail_stage_action_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("mail_stage_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action_type", sa.String(length=64), nullable=False),
        sa.Column("result_status", sa.String(length=32), nullable=False, server_default="ok"),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["mail_stage_item_id"], ["mail_stage_items.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_mail_stage_action_events_action_type", "mail_stage_action_events", ["action_type"], unique=False)
    op.create_index("ix_mail_stage_action_events_mail_stage_item_id", "mail_stage_action_events", ["mail_stage_item_id"], unique=False)
    op.create_index(
        "ix_mail_stage_action_events_item_created",
        "mail_stage_action_events",
        ["mail_stage_item_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_mail_stage_action_events_item_created", table_name="mail_stage_action_events")
    op.drop_index("ix_mail_stage_action_events_mail_stage_item_id", table_name="mail_stage_action_events")
    op.drop_index("ix_mail_stage_action_events_action_type", table_name="mail_stage_action_events")
    op.drop_table("mail_stage_action_events")
