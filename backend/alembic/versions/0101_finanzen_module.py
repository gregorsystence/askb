"""Finanzen module tables migration.

Revision ID: 0101_finanzen_module
Revises: 0100_document_value_buzzwords_id_default
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0101_finanzen_module"
down_revision: Union[str, Sequence[str], None] = "0100_document_value_buzzwords_id_default"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "payments_import_state",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("source", sa.String(32), nullable=False, unique=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("lock_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("meta", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_table(
        "payments_stage_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="queued"),
        sa.Column("mode", sa.String(24), nullable=False, server_default="delta"),
        sa.Column("total_seen", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_inserted", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_payments_stage_runs_status", "payments_stage_runs", ["status"])

    op.create_table(
        "payments_to_classify",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("bb_external_id", sa.String(128), nullable=False),
        sa.Column("booking_date", sa.Date(), nullable=True),
        sa.Column("value_date", sa.Date(), nullable=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(8), nullable=False, server_default="EUR"),
        sa.Column("direction", sa.String(16), nullable=True),
        sa.Column("counterparty_name", sa.String(512), nullable=True),
        sa.Column("counterparty_iban", sa.String(64), nullable=True),
        sa.Column("counterparty_bic", sa.String(32), nullable=True),
        sa.Column("purpose", sa.Text(), nullable=True),
        sa.Column("mandant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mandants.id", ondelete="SET NULL"), nullable=True),
        sa.Column("raw_payload", postgresql.JSONB(), nullable=True),
        sa.Column("import_batch_id", sa.String(64), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("stage_item_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("bb_external_id", "import_batch_id", name="uq_payments_to_classify_bb_batch"),
    )
    op.create_index("ix_payments_to_classify_bb_external_id", "payments_to_classify", ["bb_external_id"])
    op.create_index("ix_payments_to_classify_status_booking", "payments_to_classify", ["status", "booking_date"])

    op.create_table(
        "payments_stage_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("payments_stage_runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("queue_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("payments_to_classify.id", ondelete="SET NULL"), nullable=True),
        sa.Column("bb_external_id", sa.String(128), nullable=True),
        sa.Column("booking_date", sa.Date(), nullable=True),
        sa.Column("value_date", sa.Date(), nullable=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(8), nullable=False, server_default="EUR"),
        sa.Column("direction", sa.String(16), nullable=True),
        sa.Column("counterparty_name", sa.String(512), nullable=True),
        sa.Column("counterparty_iban", sa.String(64), nullable=True),
        sa.Column("counterparty_bic", sa.String(32), nullable=True),
        sa.Column("purpose", sa.Text(), nullable=True),
        sa.Column("own_iban", sa.String(64), nullable=True),
        sa.Column("own_bic", sa.String(32), nullable=True),
        sa.Column("own_account_holder", sa.String(255), nullable=True),
        sa.Column("entity_kind", sa.String(32), nullable=True),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("entity_role", sa.String(16), nullable=True),
        sa.Column("bank_account_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("banking_accounts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("matching_status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("matching_reasons", postgresql.JSONB(), nullable=True),
        sa.Column("field_signals", postgresql.JSONB(), nullable=True),
        sa.Column("bb_payload", postgresql.JSONB(), nullable=True),
        sa.Column("commit_eligible", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("blocking_reasons", postgresql.JSONB(), nullable=True),
        sa.Column("processing_state", sa.String(24), nullable=False, server_default="ready"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_payments_stage_items_run_id", "payments_stage_items", ["run_id"])
    op.create_index("ix_payments_stage_items_matching_status", "payments_stage_items", ["matching_status"])

    op.create_table(
        "accounts_payments",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("booking_date", sa.Date(), nullable=True),
        sa.Column("value_date", sa.Date(), nullable=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(8), nullable=False, server_default="EUR"),
        sa.Column("direction", sa.String(16), nullable=True),
        sa.Column("counterparty_name", sa.String(512), nullable=True),
        sa.Column("counterparty_iban", sa.String(64), nullable=True),
        sa.Column("counterparty_bic", sa.String(32), nullable=True),
        sa.Column("own_iban", sa.String(64), nullable=True),
        sa.Column("own_bic", sa.String(32), nullable=True),
        sa.Column("own_account_holder", sa.String(255), nullable=True),
        sa.Column("purpose", sa.Text(), nullable=True),
        sa.Column("entity_kind", sa.String(32), nullable=True),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("entity_role", sa.String(16), nullable=True),
        sa.Column("bank_account_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("banking_accounts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("bb_external_id", sa.String(128), nullable=True),
        sa.Column("bb_payload", postgresql.JSONB(), nullable=True),
        sa.Column("matching_status", sa.String(24), nullable=False, server_default="matched"),
        sa.Column("matching_reasons", postgresql.JSONB(), nullable=True),
        sa.Column("mandant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mandants.id", ondelete="SET NULL"), nullable=True),
        sa.Column("stage_item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("payments_stage_items.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_accounts_payments_booking_date", "accounts_payments", ["booking_date"])
    op.create_index("ix_accounts_payments_entity_kind", "accounts_payments", ["entity_kind"])
    op.create_index("ix_accounts_payments_matching_status", "accounts_payments", ["matching_status"])

    op.create_table(
        "finanzamt_contacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("mandant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mandants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("office_name", sa.String(255), nullable=False),
        sa.Column("clerk_name", sa.String(255), nullable=True),
        sa.Column("file_reference", sa.String(128), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("phone", sa.String(64), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_finanzamt_contacts_mandant_id", "finanzamt_contacts", ["mandant_id"])

    op.create_table(
        "documents_finanzamt",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("mandant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mandants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("document_date", sa.Date(), nullable=True),
        sa.Column("doc_type", sa.String(64), nullable=True),
        sa.Column("storage_path", sa.String(1024), nullable=True),
        sa.Column("mail_stage_attachment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mail_stage_attachments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("meta", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_documents_finanzamt_mandant_id", "documents_finanzamt", ["mandant_id"])

    op.create_table(
        "finanzamt_cases",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("mandant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mandants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="open"),
        sa.Column("deadline", sa.Date(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("contact_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("finanzamt_contacts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_finanzamt_cases_mandant_id", "finanzamt_cases", ["mandant_id"])


def downgrade() -> None:
    op.drop_table("finanzamt_cases")
    op.drop_table("documents_finanzamt")
    op.drop_table("finanzamt_contacts")
    op.drop_table("accounts_payments")
    op.drop_table("payments_stage_items")
    op.drop_table("payments_to_classify")
    op.drop_table("payments_stage_runs")
    op.drop_table("payments_import_state")
