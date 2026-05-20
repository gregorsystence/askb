"""Add abwesenheitsnotiz document type and supplier_contacts table.

Revision ID: 0045_abwesenheitsnotiz_supplier_contacts
Revises: 0044_rechnungs_nr_buzzword
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0045_abwesenheit_suppliers"
down_revision: Union[str, Sequence[str], None] = "0044_rechnungs_nr_buzzword"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    with op.get_context().autocommit_block():
        bind.execute(
            sa.text("ALTER TYPE document_type_code ADD VALUE IF NOT EXISTS 'abwesenheitsnotiz'")
        )

    bind.execute(
        sa.text(
            """
            INSERT INTO document_types
                (code, label_de, has_expiry, is_mandatory_default, created_at, updated_at,
                 file_format, storage_target_table, storage_data_table)
            VALUES
                ('abwesenheitsnotiz', 'Abwesenheitsnotiz', false, false, now(), now(),
                 'PDF', 'documents_email', 'documents_email')
            ON CONFLICT (code) DO UPDATE
            SET
                label_de = EXCLUDED.label_de,
                file_format = EXCLUDED.file_format,
                storage_target_table = EXCLUDED.storage_target_table,
                storage_data_table = EXCLUDED.storage_data_table,
                updated_at = now()
            """
        )
    )

    op.create_table(
        "supplier_contacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column(
            "supplier_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("suppliers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("first_name", sa.String(length=255), nullable=True),
        sa.Column("last_name", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("phone", sa.String(length=64), nullable=True),
        sa.Column("position", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_supplier_contacts_supplier_id", "supplier_contacts", ["supplier_id"], unique=False)
    op.create_index("ix_supplier_contacts_email", "supplier_contacts", ["email"], unique=False)
    op.create_index("ix_supplier_contacts_name", "supplier_contacts", ["last_name", "first_name"], unique=False)
    op.alter_column("supplier_contacts", "active", server_default=None)


def downgrade() -> None:
    op.drop_index("ix_supplier_contacts_name", table_name="supplier_contacts")
    op.drop_index("ix_supplier_contacts_email", table_name="supplier_contacts")
    op.drop_index("ix_supplier_contacts_supplier_id", table_name="supplier_contacts")
    op.drop_table("supplier_contacts")
    op.execute(
        sa.text(
            "DELETE FROM document_types WHERE code = CAST(:code AS document_type_code)"
        ).bindparams(code="abwesenheitsnotiz")
    )
