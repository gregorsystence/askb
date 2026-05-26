"""payments_csv_reference table for bank CSV enrichment.

Revision ID: 0105_payments_csv_reference
Revises: 0104_payments_posting_buzzwords
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0105_payments_csv_reference"
down_revision: Union[str, Sequence[str], None] = "0104_payments_posting_buzzwords"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "payments_csv_reference",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("import_batch_id", sa.String(length=64), nullable=False),
        sa.Column("source_filename", sa.String(length=255), nullable=False),
        sa.Column("source_bank_profile", sa.String(length=16), nullable=False),
        sa.Column("csv_row_no", sa.Integer(), nullable=False),
        sa.Column("row_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("booking_date", sa.Date(), nullable=True),
        sa.Column("value_date", sa.Date(), nullable=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("signed_amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="EUR"),
        sa.Column("direction", sa.String(length=16), nullable=True),
        sa.Column("counterparty_name", sa.String(length=512), nullable=True),
        sa.Column("counterparty_iban", sa.String(length=64), nullable=True),
        sa.Column("counterparty_bic", sa.String(length=32), nullable=True),
        sa.Column("account_holder_name", sa.String(length=255), nullable=True),
        sa.Column("own_iban", sa.String(length=64), nullable=True),
        sa.Column("own_account_label", sa.String(length=128), nullable=True),
        sa.Column("purpose", sa.Text(), nullable=True),
        sa.Column("transaction_type", sa.String(length=64), nullable=True),
        sa.Column("customer_reference", sa.String(length=128), nullable=True),
        sa.Column("creditor_id", sa.String(length=64), nullable=True),
        sa.Column("mandate_reference", sa.String(length=128), nullable=True),
        sa.Column("raw_csv_row", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("column_mapping", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("match_status", sa.String(length=24), nullable=False, server_default="unmatched"),
        sa.Column("match_method", sa.String(length=32), nullable=True),
        sa.Column("match_confidence", sa.Numeric(5, 3), nullable=True),
        sa.Column("matched_queue_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("enriched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("match_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["matched_queue_id"], ["payments_to_classify.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("import_batch_id", "row_fingerprint", name="uq_payments_csv_ref_batch_fingerprint"),
    )
    op.create_index("ix_payments_csv_reference_import_batch_id", "payments_csv_reference", ["import_batch_id"])
    op.create_index("ix_payments_csv_reference_source_bank_profile", "payments_csv_reference", ["source_bank_profile"])
    op.create_index("ix_payments_csv_reference_row_fingerprint", "payments_csv_reference", ["row_fingerprint"])
    op.create_index("ix_payments_csv_reference_booking_date", "payments_csv_reference", ["booking_date"])
    op.create_index("ix_payments_csv_reference_counterparty_iban", "payments_csv_reference", ["counterparty_iban"])
    op.create_index("ix_payments_csv_reference_customer_reference", "payments_csv_reference", ["customer_reference"])
    op.create_index("ix_payments_csv_reference_match_status", "payments_csv_reference", ["match_status"])
    op.create_index("ix_payments_csv_reference_matched_queue_id", "payments_csv_reference", ["matched_queue_id"])
    op.create_index(
        "ix_payments_csv_ref_booking_amount",
        "payments_csv_reference",
        ["booking_date", "amount"],
    )


def downgrade() -> None:
    op.drop_index("ix_payments_csv_ref_booking_amount", table_name="payments_csv_reference")
    op.drop_index("ix_payments_csv_reference_matched_queue_id", table_name="payments_csv_reference")
    op.drop_index("ix_payments_csv_reference_match_status", table_name="payments_csv_reference")
    op.drop_index("ix_payments_csv_reference_customer_reference", table_name="payments_csv_reference")
    op.drop_index("ix_payments_csv_reference_counterparty_iban", table_name="payments_csv_reference")
    op.drop_index("ix_payments_csv_reference_booking_date", table_name="payments_csv_reference")
    op.drop_index("ix_payments_csv_reference_row_fingerprint", table_name="payments_csv_reference")
    op.drop_index("ix_payments_csv_reference_source_bank_profile", table_name="payments_csv_reference")
    op.drop_index("ix_payments_csv_reference_import_batch_id", table_name="payments_csv_reference")
    op.drop_table("payments_csv_reference")
