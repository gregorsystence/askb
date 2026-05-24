"""Rename documents_customer to documents_projects."""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0088_documents_projects"
down_revision: Union[str, Sequence[str], None] = "0087_banking_entity_matching"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    exists = conn.execute(
        sa.text(
            "SELECT 1 FROM information_schema.tables WHERE table_name = 'documents_customer'"
        )
    ).scalar()
    if exists:
        op.rename_table("documents_customer", "documents_projects")
    conn.execute(
        sa.text(
            """
            UPDATE document_types
            SET storage_data_table = 'documents_projects'
            WHERE storage_data_table = 'documents_customer' AND deleted_at IS NULL
            """
        )
    )


def downgrade() -> None:
    conn = op.get_bind()
    exists = conn.execute(
        sa.text(
            "SELECT 1 FROM information_schema.tables WHERE table_name = 'documents_projects'"
        )
    ).scalar()
    if exists:
        op.rename_table("documents_projects", "documents_customer")
    conn.execute(
        sa.text(
            """
            UPDATE document_types
            SET storage_data_table = 'documents_customer'
            WHERE storage_data_table = 'documents_projects' AND deleted_at IS NULL
            """
        )
    )
