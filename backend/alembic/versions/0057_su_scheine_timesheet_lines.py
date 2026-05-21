"""Add su_scheine document type and documents_timesheet_lines table.

Revision ID: 0057_su_scheine_timesheet_lines
Revises: 0056_documents_customer
Create Date: 2026-05-20
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0057_su_scheine_timesheet_lines"
down_revision: Union[str, Sequence[str], None] = "0056_documents_customer"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    with op.get_context().autocommit_block():
        bind.execute(sa.text("ALTER TYPE document_type_code ADD VALUE IF NOT EXISTS 'su_scheine'"))
    bind.execute(
        sa.text(
            """
            INSERT INTO document_types (id, code, label_de, file_format, storage_data_table, storage_target_table,
                                        has_expiry, is_mandatory_default, allowed_entity_kinds, created_at, updated_at)
            SELECT gen_random_uuid(), 'su_scheine', 'SU-Scheine', 'PDF', 'documents', 'documents',
                   FALSE, FALSE, ARRAY['subunternehmer']::varchar[], now(), now()
            WHERE NOT EXISTS (SELECT 1 FROM document_types WHERE code = 'su_scheine')
            """
        )
    )

    op.create_table(
        "documents_timesheet_lines",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("timesheet_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("subunternehmer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("subunternehmer_name", sa.String(length=255), nullable=True),
        sa.Column("datum", sa.Date(), nullable=True),
        sa.Column("baustelle", sa.String(length=255), nullable=True),
        sa.Column("kommt_zeit", sa.Time(), nullable=True),
        sa.Column("geht_zeit", sa.Time(), nullable=True),
        sa.Column("abzug_pause", sa.Numeric(10, 2), nullable=True),
        sa.Column("stunden_arbeitszeit", sa.Numeric(10, 2), nullable=True),
        sa.Column("extraction_source", sa.String(length=32), nullable=True),
        sa.Column("confidence", sa.Numeric(5, 2), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["timesheet_id"], ["documents_timesheets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_documents_timesheet_lines_timesheet_id", "documents_timesheet_lines", ["timesheet_id"], unique=False)
    op.create_index("ix_documents_timesheet_lines_datum", "documents_timesheet_lines", ["datum"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_documents_timesheet_lines_datum", table_name="documents_timesheet_lines")
    op.drop_index("ix_documents_timesheet_lines_timesheet_id", table_name="documents_timesheet_lines")
    op.drop_table("documents_timesheet_lines")
    bind = op.get_bind()
    bind.execute(sa.text("DELETE FROM document_types WHERE code = 'su_scheine'"))
