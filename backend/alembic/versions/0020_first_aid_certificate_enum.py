"""Add document_type_code enum value first_aid_certificate and seed row.

Revision ID: 0020_first_aid_certificate_enum
Revises: 0019_mail_storage_tables
Create Date: 2026-05-16
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0020_first_aid_certificate_enum"
down_revision: Union[str, Sequence[str], None] = "0019_mail_storage_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    exists = bind.execute(
        sa.text(
            """SELECT EXISTS (
              SELECT 1 FROM pg_enum e
              JOIN pg_type t ON t.oid = e.enumtypid
              WHERE t.typname = 'document_type_code' AND e.enumlabel = 'first_aid_certificate')"""
        )
    ).scalar()
    if not exists:
        bind.execute(sa.text("ALTER TYPE document_type_code ADD VALUE 'first_aid_certificate'"))
        # PostgreSQL requires enum value commit before usage in DML.
        op.execute(sa.text("COMMIT"))
    seed_sql = """
    INSERT INTO document_types (id, code, label_de, has_expiry, is_mandatory_default, created_at, updated_at)
    SELECT gen_random_uuid(), v.code::document_type_code, v.label_de, v.has_expiry, v.is_mandatory_default, now(), now()
    FROM (VALUES
        ('first_aid_certificate', 'Ersthelferbescheinigung', true, false)
    ) AS v(code, label_de, has_expiry, is_mandatory_default)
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
        ).bindparams(code="first_aid_certificate")
    )
