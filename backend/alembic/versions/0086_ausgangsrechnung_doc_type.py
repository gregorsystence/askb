"""Add ausgangsrechnung document type (outgoing customer invoice).

Revision ID: 0086_ausgangsrechnung_doc_type
Revises: 0085_mail_body_full_text
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0086_ausgangsrechnung_doc_type"
down_revision: Union[str, Sequence[str], None] = "0085_mail_body_full_text"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    with op.get_context().autocommit_block():
        conn.execute(sa.text("ALTER TYPE document_type_code ADD VALUE IF NOT EXISTS 'ausgangsrechnung'"))

    conn.execute(
        sa.text(
            """
            INSERT INTO document_types
                (id, code, label_de, file_format, storage_data_table, storage_target_table, allowed_entity_kinds, has_expiry, is_mandatory_default, created_at, updated_at)
            SELECT gen_random_uuid(), 'ausgangsrechnung', 'Ausgangsrechnung', 'PDF', 'documents_invoices', 'documents_invoices', ARRAY['mandant','kunde']::varchar[], false, false, now(), now()
            WHERE NOT EXISTS (
                SELECT 1 FROM document_types WHERE code = 'ausgangsrechnung' AND deleted_at IS NULL
            )
            """
        )
    )


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text("UPDATE document_types SET deleted_at = now() WHERE code = 'ausgangsrechnung' AND deleted_at IS NULL")
    )
