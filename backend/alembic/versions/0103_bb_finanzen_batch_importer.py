"""BB finanzen batch importer: payment invoice match + bb invoice sync runs.

Revision ID: 0103_bb_finanzen_batch
Revises: 0102_finanzamt_supplier_pattern
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0103_bb_finanzen_batch"
down_revision: Union[str, Sequence[str], None] = "0102_finanzamt_supplier_pattern"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("payments_stage_runs", sa.Column("filters_json", postgresql.JSONB(), nullable=True))
    op.add_column("payments_stage_runs", sa.Column("cursor_index", sa.Integer(), nullable=False, server_default="0"))

    op.add_column(
        "payments_stage_items",
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("documents_invoices.id", ondelete="SET NULL"), nullable=True),
    )
    op.add_column("payments_stage_items", sa.Column("invoice_nr_extracted", sa.String(length=128), nullable=True))
    op.add_column("payments_stage_items", sa.Column("invoice_match_confidence", sa.Numeric(5, 3), nullable=True))
    op.add_column("payments_stage_items", sa.Column("suggested_bank_account", postgresql.JSONB(), nullable=True))
    op.create_index("ix_payments_stage_items_invoice_id", "payments_stage_items", ["invoice_id"])

    op.add_column(
        "accounts_payments",
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("documents_invoices.id", ondelete="SET NULL"), nullable=True),
    )
    op.add_column("accounts_payments", sa.Column("invoice_nr_extracted", sa.String(length=128), nullable=True))
    op.create_index("ix_accounts_payments_invoice_id", "accounts_payments", ["invoice_id"])

    op.create_table(
        "bb_invoice_sync_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="queued"),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("dry_run", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("filters_json", postgresql.JSONB(), nullable=True),
        sa.Column("total_seen", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_processed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_ok", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cursor_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_bb_invoice_sync_runs_status", "bb_invoice_sync_runs", ["status"])

    op.create_table(
        "bb_invoice_sync_run_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("bb_invoice_sync_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("documents_invoices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("invoice_nr", sa.String(length=128), nullable=True),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("envelope_json", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_bb_invoice_sync_run_items_run_id", "bb_invoice_sync_run_items", ["run_id"])


def downgrade() -> None:
    op.drop_table("bb_invoice_sync_run_items")
    op.drop_table("bb_invoice_sync_runs")
    op.drop_index("ix_accounts_payments_invoice_id", table_name="accounts_payments")
    op.drop_column("accounts_payments", "invoice_nr_extracted")
    op.drop_column("accounts_payments", "invoice_id")
    op.drop_index("ix_payments_stage_items_invoice_id", table_name="payments_stage_items")
    op.drop_column("payments_stage_items", "suggested_bank_account")
    op.drop_column("payments_stage_items", "invoice_match_confidence")
    op.drop_column("payments_stage_items", "invoice_nr_extracted")
    op.drop_column("payments_stage_items", "invoice_id")
    op.drop_column("payments_stage_runs", "cursor_index")
    op.drop_column("payments_stage_runs", "filters_json")
