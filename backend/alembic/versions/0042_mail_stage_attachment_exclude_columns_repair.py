"""Repair missing mail_stage_attachments exclude columns.

Revision ID: 0042_stage_excl_cols_fix
Revises: 0041_storage_contract_invoice
Create Date: 2026-05-18
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect


revision: str = "0042_stage_excl_cols_fix"
down_revision: Union[str, Sequence[str], None] = "0041_storage_contract_invoice"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, column: str) -> bool:
    insp = inspect(op.get_bind())
    return any(col.get("name") == column for col in insp.get_columns(table))


def upgrade() -> None:
    if not _has_column("mail_stage_attachments", "exclude_from_commit"):
        op.add_column(
            "mail_stage_attachments",
            sa.Column("exclude_from_commit", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        )
        try:
            op.create_index(
                "ix_mail_stage_attachments_exclude_from_commit",
                "mail_stage_attachments",
                ["exclude_from_commit"],
                unique=False,
            )
        except Exception:
            pass
        op.alter_column("mail_stage_attachments", "exclude_from_commit", server_default=None)

    if not _has_column("mail_stage_attachments", "exclude_reason_code"):
        op.add_column(
            "mail_stage_attachments",
            sa.Column("exclude_reason_code", sa.String(length=64), nullable=True),
        )


def downgrade() -> None:
    if _has_column("mail_stage_attachments", "exclude_reason_code"):
        op.drop_column("mail_stage_attachments", "exclude_reason_code")
    if _has_column("mail_stage_attachments", "exclude_from_commit"):
        try:
            op.drop_index("ix_mail_stage_attachments_exclude_from_commit", table_name="mail_stage_attachments")
        except Exception:
            pass
        op.drop_column("mail_stage_attachments", "exclude_from_commit")
