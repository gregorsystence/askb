"""Add full mail body text + HTML columns for stage and committed emails.

Revision ID: 0085_mail_body_full_text
Revises: 0084_emailteam_enum_repair
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0085_mail_body_full_text"
down_revision: Union[str, Sequence[str], None] = "0084_emailteam_enum_repair"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("mail_stage_items", sa.Column("body_text", sa.Text(), nullable=True))
    op.add_column("mail_stage_items", sa.Column("body_html", sa.Text(), nullable=True))
    op.add_column("mail_stage_items", sa.Column("body_content_type", sa.String(length=16), nullable=True))
    op.add_column("documents_emails", sa.Column("body_html", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("documents_emails", "body_html")
    op.drop_column("mail_stage_items", "body_content_type")
    op.drop_column("mail_stage_items", "body_html")
    op.drop_column("mail_stage_items", "body_text")
