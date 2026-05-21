"""Stage-1 contract doc type: expiry + entity kinds.

Revision ID: 0059_contract_doc_type_entities
Revises: 0058_email_att_storage_path
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0059_contract_doc_type_entities"
down_revision: Union[str, None] = "0058_email_att_storage_path"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE document_types
            SET has_expiry = true,
                is_mandatory_default = false,
                storage_data_table = 'documents_contracts',
                storage_target_table = 'documents_contracts',
                allowed_entity_kinds = ARRAY['lieferant','kunde','mandant']::varchar[]
            WHERE code = 'contract'
            """
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE document_types
            SET has_expiry = false,
                is_mandatory_default = false,
                storage_data_table = 'documents',
                storage_target_table = 'documents',
                allowed_entity_kinds = NULL
            WHERE code = 'contract'
            """
        )
    )
