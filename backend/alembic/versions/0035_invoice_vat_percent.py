"""Add VAT percent to documents_invoices.

Revision ID: 0035_invoice_vat_percent
Revises: 0034_document_mandant_refs
Create Date: 2026-05-17
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0035_invoice_vat_percent"
down_revision: Union[str, Sequence[str], None] = "0034_document_mandant_refs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("documents_invoices", sa.Column("value_vat_percent", sa.Numeric(5, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("documents_invoices", "value_vat_percent")

