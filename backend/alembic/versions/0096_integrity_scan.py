"""Alembic migration: integrity scan tables."""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0096_integrity_scan"
down_revision: Union[str, Sequence[str], None] = "0095_fehlerfixes_storage"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "integrity_scan_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("files_scanned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("files_hashed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("findings_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("summary_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_integrity_scan_runs_status", "integrity_scan_runs", ["status"])

    op.create_table(
        "integrity_findings",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("group_id", sa.String(length=128), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("file_path", sa.String(length=1024), nullable=True),
        sa.Column("row_id", sa.String(length=64), nullable=True),
        sa.Column("storage_table", sa.String(length=64), nullable=True),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["integrity_scan_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_integrity_findings_run_id", "integrity_findings", ["run_id"])
    op.create_index("ix_integrity_findings_kind", "integrity_findings", ["kind"])
    op.create_index("ix_integrity_findings_group_id", "integrity_findings", ["group_id"])
    op.create_index("ix_integrity_findings_content_hash", "integrity_findings", ["content_hash"])
    op.create_index("ix_integrity_findings_run_kind", "integrity_findings", ["run_id", "kind"])

    op.create_table(
        "integrity_file_cache",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("file_path", sa.String(length=1024), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("mtime_ns", sa.BigInteger(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("file_path"),
    )
    op.create_index("ix_integrity_file_cache_content_hash", "integrity_file_cache", ["content_hash"])


def downgrade() -> None:
    op.drop_index("ix_integrity_file_cache_content_hash", table_name="integrity_file_cache")
    op.drop_table("integrity_file_cache")
    op.drop_index("ix_integrity_findings_run_kind", table_name="integrity_findings")
    op.drop_index("ix_integrity_findings_content_hash", table_name="integrity_findings")
    op.drop_index("ix_integrity_findings_group_id", table_name="integrity_findings")
    op.drop_index("ix_integrity_findings_kind", table_name="integrity_findings")
    op.drop_index("ix_integrity_findings_run_id", table_name="integrity_findings")
    op.drop_table("integrity_findings")
    op.drop_index("ix_integrity_scan_runs_status", table_name="integrity_scan_runs")
    op.drop_table("integrity_scan_runs")
