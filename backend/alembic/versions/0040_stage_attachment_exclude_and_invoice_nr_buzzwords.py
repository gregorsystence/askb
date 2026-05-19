"""Add stage attachment exclude flags and invoice_nr buzzword catalog.

Revision ID: 0040_stage_exclude_buzzwords
Revises: 0039_sp_copy_status
Create Date: 2026-05-18
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0040_stage_exclude_buzzwords"
down_revision: Union[str, Sequence[str], None] = "0039_sp_copy_status"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "mail_stage_attachments",
        sa.Column("exclude_from_commit", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "mail_stage_attachments",
        sa.Column("exclude_reason_code", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ix_mail_stage_attachments_exclude_from_commit",
        "mail_stage_attachments",
        ["exclude_from_commit"],
        unique=False,
    )
    op.alter_column("mail_stage_attachments", "exclude_from_commit", server_default=None)

    op.create_table(
        "document_value_buzzwords",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("field_key", sa.String(length=64), nullable=False),
        sa.Column("locale", sa.String(length=16), nullable=True),
        sa.Column("pattern", sa.Text(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("is_regex", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_document_value_buzzwords_field_key",
        "document_value_buzzwords",
        ["field_key"],
        unique=False,
    )
    op.create_index(
        "ix_document_value_buzzwords_locale",
        "document_value_buzzwords",
        ["locale"],
        unique=False,
    )
    op.create_index(
        "ix_document_value_buzzwords_is_active",
        "document_value_buzzwords",
        ["is_active"],
        unique=False,
    )
    op.create_index(
        "ix_doc_value_buzzwords_field_active",
        "document_value_buzzwords",
        ["field_key", "is_active"],
        unique=False,
    )

    op.execute(
        sa.text(
            """
            INSERT INTO document_value_buzzwords
                (id, field_key, locale, pattern, priority, is_regex, is_active, created_at, updated_at)
            VALUES
                ('4e72e7f0-2ccd-4a95-a9bd-bde250bd8d21', 'invoice_nr', 'de', '\\\\brechnung(\\\\s*(nr\\\\.?|nummer))?\\\\s*[:#\\\\-]?\\\\s*([A-Z0-9][A-Z0-9/\\\\.\\\\-]{2,})', 300, true, true, now(), now()),
                ('7f2067ef-55bb-46aa-a5d7-4a5a15f2c7cc', 'invoice_nr', 'en', '\\\\binvoice(\\\\s*(no\\\\.?|number|nr\\\\.?))?\\\\s*[:#\\\\-]?\\\\s*([A-Z0-9][A-Z0-9/\\\\.\\\\-]{2,})', 300, true, true, now(), now()),
                ('c2643daa-b3c1-40fe-b7db-a97172e91a57', 'invoice_nr', 'pl', '\\\\bfaktura(\\\\s*(nr\\\\.?|numer))?\\\\s*[:#\\\\-]?\\\\s*([A-Z0-9][A-Z0-9/\\\\.\\\\-]{2,})', 300, true, true, now(), now()),
                ('07089037-fec7-46f3-b10e-39f89bd9ea8d', 'invoice_nr', 'pl', '\\\\b(numer\\\\s+faktury|nr\\\\s+faktury)\\\\s*[:#\\\\-]?\\\\s*([A-Z0-9][A-Z0-9/\\\\.\\\\-]{2,})', 320, true, true, now(), now())
            """
        )
    )


def downgrade() -> None:
    op.drop_index("ix_doc_value_buzzwords_field_active", table_name="document_value_buzzwords")
    op.drop_index("ix_document_value_buzzwords_is_active", table_name="document_value_buzzwords")
    op.drop_index("ix_document_value_buzzwords_locale", table_name="document_value_buzzwords")
    op.drop_index("ix_document_value_buzzwords_field_key", table_name="document_value_buzzwords")
    op.drop_table("document_value_buzzwords")

    op.drop_index("ix_mail_stage_attachments_exclude_from_commit", table_name="mail_stage_attachments")
    op.drop_column("mail_stage_attachments", "exclude_reason_code")
    op.drop_column("mail_stage_attachments", "exclude_from_commit")
