"""Add mobile_phone and email_aliases to mandant_contacts.

Revision ID: 0077_mandant_contact_phones_aliases
Revises: 0076_doc_type_compound_buzzwords
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0077_mandant_contact_phones_aliases"
down_revision: Union[str, None] = "0076_doc_type_compound_buzzwords"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("mandant_contacts", sa.Column("mobile_phone", sa.String(length=64), nullable=True))
    op.add_column(
        "mandant_contacts",
        sa.Column("email_aliases", postgresql.ARRAY(sa.String(length=255)), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("mandant_contacts", "email_aliases")
    op.drop_column("mandant_contacts", "mobile_phone")
