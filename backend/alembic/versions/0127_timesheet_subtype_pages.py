"""0127 — Timesheet subtype discriminator + page/group columns (additive).

Adds a non-destructive ``document_subtype`` discriminator and optional
page-bundle columns to ``documents_timesheets`` so the existing
``customer_timesheet`` / ``subcontractor_timesheet`` doc types can carry the
three timesheet formats (tisoware / standard_a / standard_b) and per-page
splits without introducing new top-level doc-type codes.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0127_timesheet_subtype_pages"
down_revision: Union[str, Sequence[str], None] = "0126_payment_posting_mopla_bewegt"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "documents_timesheets",
        sa.Column("document_subtype", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "documents_timesheets",
        sa.Column("document_group_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "documents_timesheets",
        sa.Column("page_index", sa.Integer(), nullable=True),
    )
    op.add_column(
        "documents_timesheets",
        sa.Column("page_count", sa.Integer(), nullable=True),
    )
    op.create_index(
        "ix_documents_timesheets_group",
        "documents_timesheets",
        ["document_group_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_documents_timesheets_group", table_name="documents_timesheets")
    op.drop_column("documents_timesheets", "page_count")
    op.drop_column("documents_timesheets", "page_index")
    op.drop_column("documents_timesheets", "document_group_id")
    op.drop_column("documents_timesheets", "document_subtype")
