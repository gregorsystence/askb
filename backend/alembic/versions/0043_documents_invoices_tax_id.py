"""Add tax_id to documents_invoices."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0043_documents_invoices_tax_id"
down_revision = "0042_stage_excl_cols_fix"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "documents_invoices",
        sa.Column("tax_id", sa.String(length=64), nullable=True),
    )
    op.create_index("ix_documents_invoices_tax_id", "documents_invoices", ["tax_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_documents_invoices_tax_id", table_name="documents_invoices")
    op.drop_column("documents_invoices", "tax_id")
