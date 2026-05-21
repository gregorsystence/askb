"""Additional document types: order/contract attachments, construction plans.

Revision ID: 0067_additional_doc_types
Revises: 0066_session_started_at
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0067_additional_doc_types"
down_revision: Union[str, None] = "0066_session_started_at"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DOC_TYPES = [
    ("order_attachment", "Anhang Bestellung", "documents", ["kunde", "subunternehmer", "mandant", "kundenkontakt"]),
    ("contract_attachment", "Anhang Vertrag", "documents", ["kunde", "lieferant", "mandant", "kundenkontakt"]),
    ("construction_plan", "Baustellenplan", "documents_customer", ["kunde", "mandant", "kundenkontakt"]),
]


def upgrade() -> None:
    conn = op.get_bind()
    with op.get_context().autocommit_block():
        for code, *_ in _DOC_TYPES:
            conn.execute(sa.text(f"ALTER TYPE document_type_code ADD VALUE IF NOT EXISTS '{code}'"))
    for code, label_de, storage, kinds in _DOC_TYPES:
        conn.execute(
            sa.text(
                """
                INSERT INTO document_types
                    (id, code, label_de, file_format, storage_data_table, storage_target_table, allowed_entity_kinds, has_expiry, is_mandatory_default, created_at, updated_at)
                SELECT gen_random_uuid(), :code, :label_de, 'PDF', :storage, :storage, :kinds, false, false, now(), now()
                WHERE NOT EXISTS (
                    SELECT 1 FROM document_types WHERE code = :code AND deleted_at IS NULL
                )
                """
            ),
            {"code": code, "label_de": label_de, "storage": storage, "kinds": kinds},
        )


def downgrade() -> None:
    conn = op.get_bind()
    for code, *_ in _DOC_TYPES:
        conn.execute(
            sa.text("UPDATE document_types SET deleted_at = now() WHERE code = :code AND deleted_at IS NULL"),
            {"code": code},
        )
