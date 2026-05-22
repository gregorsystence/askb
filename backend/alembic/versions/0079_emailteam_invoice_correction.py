"""Add emailteam document type and invoice correction buzzwords.

Revision ID: 0079_emailteam_invoice_correction
Revises: 0078_documents_issue_date
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0079_emailteam_invoice_correction"
down_revision: Union[str, Sequence[str], None] = "0078_documents_issue_date"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_BUZZWORDS: list[tuple[str, str, str, str, int, bool]] = [
    ("d1d2d3d4-1111-4222-8333-444455556701", "doc_type_subcontractor_invoice", "de", "rechnungskorrektur", 360, False),
    ("d1d2d3d4-1111-4222-8333-444455556702", "doc_type_subcontractor_invoice", "de", "korrekturrechnung", 355, False),
    ("d1d2d3d4-1111-4222-8333-444455556703", "doc_type_subcontractor_invoice", "de", "gutschrift", 350, False),
    ("d1d2d3d4-1111-4222-8333-444455556704", "doc_type_supplier_invoice", "de", "rechnungskorrektur", 360, False),
    ("d1d2d3d4-1111-4222-8333-444455556705", "doc_type_supplier_invoice", "de", "gutschrift", 350, False),
    ("d1d2d3d4-1111-4222-8333-444455556706", "is_correction", "de", "rechnungskorrektur", 400, False),
    ("d1d2d3d4-1111-4222-8333-444455556707", "is_correction", "de", "gutschrift", 390, False),
]


def upgrade() -> None:
    conn = op.get_bind()
    with op.get_context().autocommit_block():
        conn.execute(sa.text("ALTER TYPE document_type_code ADD VALUE IF NOT EXISTS 'emailteam'"))
    conn.execute(
        sa.text(
            """
            INSERT INTO document_types
                (id, code, label_de, file_format, storage_data_table, storage_target_table, allowed_entity_kinds, has_expiry, is_mandatory_default, created_at, updated_at)
            SELECT gen_random_uuid(), 'emailteam', 'E-Mail Team', 'PDF', 'documents_email', 'documents_email', ARRAY['mandant']::varchar[], false, false, now(), now()
            WHERE NOT EXISTS (
                SELECT 1 FROM document_types WHERE code = 'emailteam' AND deleted_at IS NULL
            )
            """
        )
    )
    for buzz_id, field_key, locale, pattern, priority, is_regex in _BUZZWORDS:
        exists = conn.execute(
            sa.text("SELECT 1 FROM document_value_buzzwords WHERE id = CAST(:id AS uuid)"),
            {"id": buzz_id},
        ).scalar_one_or_none()
        if exists:
            continue
        conn.execute(
            sa.text(
                """
                INSERT INTO document_value_buzzwords
                    (id, field_key, locale, pattern, priority, is_regex, is_active, created_at, updated_at)
                VALUES
                    (CAST(:id AS uuid), :field_key, :locale, :pattern, :priority, :is_regex, true, now(), now())
                """
            ),
            {
                "id": buzz_id,
                "field_key": field_key,
                "locale": locale,
                "pattern": pattern,
                "priority": priority,
                "is_regex": is_regex,
            },
        )


def downgrade() -> None:
    conn = op.get_bind()
    for buzz_id, *_ in _BUZZWORDS:
        conn.execute(
            sa.text("DELETE FROM document_value_buzzwords WHERE id = CAST(:id AS uuid)"),
            {"id": buzz_id},
        )
    conn.execute(
        sa.text("UPDATE document_types SET deleted_at = now() WHERE code = 'emailteam' AND deleted_at IS NULL")
    )
