"""Rename accounts_payments to banking_account_payments.

Revision ID: 0109_rename_accounts_payments
Revises: 0108_banking_accounts_id_default
"""
from __future__ import annotations

from alembic import op

revision: str = "0109_rename_accounts_payments"
down_revision: str | None = "0108_banking_accounts_id_default"
branch_labels = None
depends_on = None

_INDEX_RENAMES = (
    ("ix_accounts_payments_booking_date", "ix_banking_account_payments_booking_date"),
    ("ix_accounts_payments_entity_kind", "ix_banking_account_payments_entity_kind"),
    ("ix_accounts_payments_invoice_id", "ix_banking_account_payments_invoice_id"),
    ("ix_accounts_payments_matching_status", "ix_banking_account_payments_matching_status"),
)


def upgrade() -> None:
    op.rename_table("accounts_payments", "banking_account_payments")
    op.execute("ALTER INDEX accounts_payments_pkey RENAME TO banking_account_payments_pkey")
    for old_name, new_name in _INDEX_RENAMES:
        op.execute(f"ALTER INDEX IF EXISTS {old_name} RENAME TO {new_name}")


def downgrade() -> None:
    for old_name, new_name in _INDEX_RENAMES:
        op.execute(f"ALTER INDEX IF EXISTS {new_name} RENAME TO {old_name}")
    op.execute("ALTER INDEX banking_account_payments_pkey RENAME TO accounts_payments_pkey")
    op.rename_table("banking_account_payments", "accounts_payments")
