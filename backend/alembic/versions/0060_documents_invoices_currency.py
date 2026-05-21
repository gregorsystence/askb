"""Add currency column to documents_invoices.

Revision ID: 0060_documents_invoices_currency
Revises: 0059_contract_doc_type_entities
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0060_documents_invoices_currency"
down_revision: Union[str, None] = "0059_contract_doc_type_entities"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "documents_invoices",
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="EUR"),
    )


def downgrade() -> None:
    op.drop_column("documents_invoices", "currency")
