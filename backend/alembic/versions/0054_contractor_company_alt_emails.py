"""Contractor company and alternate email fields.

Revision ID: 0054_contractor_company_alt_emails
Revises: 0053_entity_email_match_patterns
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect


revision: str = "0054_contractor_alt_emails"
down_revision: Union[str, Sequence[str], None] = "0053_entity_email_match_patterns"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, col: str) -> bool:
    bind = op.get_bind()
    insp = inspect(bind)
    return any(c.get("name") == col for c in insp.get_columns(table))


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    if not _has_column(table, str(column.name)):
        op.add_column(table, column)


def upgrade() -> None:
    _add_column_if_missing("contractors", sa.Column("contractor_company", sa.String(length=255), nullable=True))
    _add_column_if_missing("contractors", sa.Column("contractor_email_alt_1", sa.String(length=255), nullable=True))
    _add_column_if_missing("contractors", sa.Column("contractor_email_alt_2", sa.String(length=255), nullable=True))


def downgrade() -> None:
    if _has_column("contractors", "contractor_email_alt_2"):
        op.drop_column("contractors", "contractor_email_alt_2")
    if _has_column("contractors", "contractor_email_alt_1"):
        op.drop_column("contractors", "contractor_email_alt_1")
    if _has_column("contractors", "contractor_company"):
        op.drop_column("contractors", "contractor_company")
