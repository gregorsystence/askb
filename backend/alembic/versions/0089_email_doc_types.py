"""Add email-level document types for mail classification."""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0089_email_doc_types"
down_revision: Union[str, Sequence[str], None] = "0088_documents_projects"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EMAIL_TYPES = (
    ("email_stundenabrechnung", "Email Stundenabrechnung"),
    ("email_rechnungen", "Email Rechnungen"),
    ("email_bestellungen", "Email Bestellungen"),
    ("email_organisation", "Email Organisation"),
)


def upgrade() -> None:
    conn = op.get_bind()
    for code, label in EMAIL_TYPES:
        with op.get_context().autocommit_block():
            conn.execute(sa.text(f"ALTER TYPE document_type_code ADD VALUE IF NOT EXISTS '{code}'"))
        conn.execute(
            sa.text(
                """
                INSERT INTO document_types
                    (id, code, label_de, file_format, storage_data_table, storage_target_table,
                     allowed_entity_kinds, has_expiry, is_mandatory_default, created_at, updated_at)
                SELECT gen_random_uuid(), :code, :label, 'EMAIL', 'documents_email', 'documents_email',
                       ARRAY['mandant','subunternehmer','lieferant','kunde']::varchar[],
                       false, false, now(), now()
                WHERE NOT EXISTS (
                    SELECT 1 FROM document_types WHERE code = :code AND deleted_at IS NULL
                )
                """
            ),
            {"code": code, "label": label},
        )


def downgrade() -> None:
    conn = op.get_bind()
    for code, _ in EMAIL_TYPES:
        conn.execute(
            sa.text("UPDATE document_types SET deleted_at = now() WHERE code = :code AND deleted_at IS NULL"),
            {"code": code},
        )
