"""Add gen_random_uuid default to other_contacts.id.

Revision ID: 0094_other_contacts_id_default
Revises: 0093_other_contacts
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0094_other_contacts_id_default"
down_revision: Union[str, Sequence[str], None] = "0093_other_contacts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "other_contacts",
        "id",
        server_default=sa.text("gen_random_uuid()"),
        existing_type=sa.UUID(),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "other_contacts",
        "id",
        server_default=None,
        existing_type=sa.UUID(),
        existing_nullable=False,
    )
