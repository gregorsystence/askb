"""Entity email match patterns for supplier/sender identity fallback.

Revision ID: 0053_entity_email_match_patterns
Revises: 0052_klassifizierung_storage
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0053_entity_email_match_patterns"
down_revision: Union[str, Sequence[str], None] = "0052_klassifizierung_storage"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "entity_email_match_patterns",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("entity_kind", sa.String(length=32), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("pattern", sa.String(length=255), nullable=False),
        sa.Column("match_mode", sa.String(length=32), nullable=False, server_default="domain_suffix"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("reason_code", sa.String(length=64), nullable=False, server_default="identity_email_pattern_match"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_entity_email_match_patterns_entity_kind", "entity_email_match_patterns", ["entity_kind"])
    op.create_index("ix_entity_email_match_patterns_entity_id", "entity_email_match_patterns", ["entity_id"])
    op.create_index("ix_entity_email_match_patterns_pattern", "entity_email_match_patterns", ["pattern"])
    op.create_index("ix_entity_email_match_patterns_active", "entity_email_match_patterns", ["active"])
    op.create_index(
        "ix_entity_email_match_patterns_entity_active",
        "entity_email_match_patterns",
        ["entity_kind", "entity_id", "active"],
    )


def downgrade() -> None:
    op.drop_index("ix_entity_email_match_patterns_entity_active", table_name="entity_email_match_patterns")
    op.drop_index("ix_entity_email_match_patterns_active", table_name="entity_email_match_patterns")
    op.drop_index("ix_entity_email_match_patterns_pattern", table_name="entity_email_match_patterns")
    op.drop_index("ix_entity_email_match_patterns_entity_id", table_name="entity_email_match_patterns")
    op.drop_index("ix_entity_email_match_patterns_entity_kind", table_name="entity_email_match_patterns")
    op.drop_table("entity_email_match_patterns")
