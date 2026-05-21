"""Add storage_path to documents_email_attachments for direct file serving.

Revision ID: 0058_email_att_storage_path
Revises: 0057_su_scheine_timesheet_lines
Create Date: 2026-05-20
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0058_email_att_storage_path"
down_revision: Union[str, None] = "0057_su_scheine_timesheet_lines"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "documents_email_attachments",
        sa.Column("storage_path", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("documents_email_attachments", "storage_path")
