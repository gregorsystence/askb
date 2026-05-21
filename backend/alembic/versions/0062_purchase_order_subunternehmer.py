"""Extend purchase_order allowed_entity_kinds with subunternehmer.

Revision ID: 0062_purchase_order_su
Revises: 0061_microsoft_invoice_buzzwords
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0062_purchase_order_su"
down_revision: Union[str, None] = "0061_microsoft_invoice_buzzwords"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            UPDATE document_types
            SET allowed_entity_kinds = ARRAY['kunde','kundenkontakt','mandant','subunternehmer']::varchar[]
            WHERE code = 'purchase_order'
            """
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            UPDATE document_types
            SET allowed_entity_kinds = ARRAY['kunde','kundenkontakt','mandant']::varchar[]
            WHERE code = 'purchase_order'
            """
        )
    )
