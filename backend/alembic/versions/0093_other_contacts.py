"""other_contacts matching sink table.

Revision ID: 0093_other_contacts
Revises: 0092_document_storage_paths
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0093_other_contacts"
down_revision: Union[str, Sequence[str], None] = "0092_document_storage_paths"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "other_contacts",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("firma", sa.String(length=255), nullable=True),
        sa.Column("contact_label", sa.String(length=255), nullable=True),
        sa.Column("entity_kind_hint", sa.String(length=32), nullable=True),
        sa.Column("contact_match_kind", sa.String(length=32), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_other_contacts_email", "other_contacts", ["email"])
    op.execute(
        sa.text(
            "CREATE UNIQUE INDEX uq_other_contacts_email_lower "
            "ON other_contacts (lower(email)) WHERE deleted_at IS NULL"
        )
    )


def downgrade() -> None:
    op.drop_index("uq_other_contacts_email_lower", table_name="other_contacts")
    op.drop_index("ix_other_contacts_email", table_name="other_contacts")
    op.drop_table("other_contacts")
