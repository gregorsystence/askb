"""Link payments_csv_reference to committed account_payments (SoT).

Revision ID: 0106_payments_csv_account_payment_link
Revises: 0105_payments_csv_reference
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0106_payments_csv_account_payment_link"
down_revision: str | None = "0105_payments_csv_reference"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "payments_csv_reference",
        sa.Column("matched_account_payment_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_payments_csv_ref_account_payment",
        "payments_csv_reference",
        "accounts_payments",
        ["matched_account_payment_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_payments_csv_reference_matched_account_payment_id",
        "payments_csv_reference",
        ["matched_account_payment_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_payments_csv_reference_matched_account_payment_id", table_name="payments_csv_reference")
    op.drop_constraint("fk_payments_csv_ref_account_payment", "payments_csv_reference", type_="foreignkey")
    op.drop_column("payments_csv_reference", "matched_account_payment_id")
