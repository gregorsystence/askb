"""Drop unused mail_commit_audit table.

Revision ID: 0048_drop_mail_commit_audit
Revises: 0047_mail_to_classify
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect


revision: str = "0048_drop_mail_commit_audit"
down_revision: Union[str, Sequence[str], None] = "0047_mail_to_classify"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(table: str) -> bool:
    bind = op.get_bind()
    insp = inspect(bind)
    return table in insp.get_table_names()


def upgrade() -> None:
    if _has_table("mail_commit_audit"):
        op.drop_table("mail_commit_audit")


def downgrade() -> None:
    # Intentionally empty — no recovery/re-create of mail_commit_audit.
    pass
