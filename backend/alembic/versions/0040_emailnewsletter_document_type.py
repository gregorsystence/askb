"""Add document_type_code enum value emailnewsletter and seed row.

Revision ID: 0040_emailnewsletter_doc_type
Revises: 0039_sp_copy_status
Create Date: 2026-05-18
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0040_emailnewsletter_doc_type"
down_revision: Union[str, Sequence[str], None] = "0039_sp_copy_status"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    exists = bind.execute(
        sa.text(
            """SELECT EXISTS (
              SELECT 1 FROM pg_enum e
              JOIN pg_type t ON t.oid = e.enumtypid
              WHERE t.typname = 'document_type_code' AND e.enumlabel = 'emailnewsletter')"""
        )
    ).scalar()
    if not exists:
        bind.execute(sa.text("ALTER TYPE document_type_code ADD VALUE 'emailnewsletter'"))
        # PostgreSQL requires enum value commit before usage in DML.
        op.execute(sa.text("COMMIT"))

    seed_sql = """
    INSERT INTO document_types (
        id, code, label_de, has_expiry, is_mandatory_default,
        created_at, updated_at, file_format, storage_target_table
    )
    SELECT gen_random_uuid(), v.code::document_type_code, v.label_de, v.has_expiry,
           v.is_mandatory_default, now(), now(), v.file_format, v.storage_target_table
    FROM (VALUES
        ('emailnewsletter', 'Emailnewsletter', false, false, 'PDF', 'documents')
    ) AS v(code, label_de, has_expiry, is_mandatory_default, file_format, storage_target_table)
    WHERE NOT EXISTS (
        SELECT 1 FROM document_types dt WHERE dt.code = v.code::document_type_code
    );
    """
    op.execute(seed_sql)


def downgrade() -> None:
    # Enum value cannot be removed safely in PostgreSQL.
    op.execute(
        sa.text(
            "DELETE FROM document_types WHERE code = CAST(:code AS document_type_code)"
        ).bindparams(code="emailnewsletter")
    )
