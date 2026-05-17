"""Add net/vat/gross amount fields to documents_invoices.

Revision ID: 0030_docs_inv_amount_breakdown
Revises: 0029_mahnung_doc_type
Create Date: 2026-05-17
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0030_docs_inv_amount_breakdown"
down_revision: Union[str, Sequence[str], None] = "0029_mahnung_doc_type"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("documents_invoices", sa.Column("value_net_euro", sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column("documents_invoices", sa.Column("value_vat_euro", sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column("documents_invoices", sa.Column("value_gross_euro", sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column(
        "documents_invoices",
        sa.Column("tax_exchange", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_index("ix_documents_invoices_tax_exchange", "documents_invoices", ["tax_exchange"], unique=False)
    op.alter_column("documents_invoices", "tax_exchange", server_default=None)


def downgrade() -> None:
    op.drop_index("ix_documents_invoices_tax_exchange", table_name="documents_invoices")
    op.drop_column("documents_invoices", "tax_exchange")
    op.drop_column("documents_invoices", "value_gross_euro")
    op.drop_column("documents_invoices", "value_vat_euro")
    op.drop_column("documents_invoices", "value_net_euro")
