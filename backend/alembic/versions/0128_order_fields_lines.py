"""0128 — Purchase order value fields + order line table (additive).

Adds the missing Bestellung value fields to ``documents_orders``
(``project_number``, net/vat/gross amounts, ``direction``) and a new
``documents_order_lines`` table for the position list. Purely additive; the
existing ``purchase_order`` doc type and its storage flow stay intact.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0128_order_fields_lines"
down_revision: Union[str, Sequence[str], None] = "0127_timesheet_subtype_pages"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "documents_orders",
        sa.Column("project_number", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "documents_orders",
        sa.Column("direction", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "documents_orders",
        sa.Column("value_net_euro", sa.Numeric(12, 2), nullable=True),
    )
    op.add_column(
        "documents_orders",
        sa.Column("value_vat_percent", sa.Numeric(5, 2), nullable=True),
    )
    op.add_column(
        "documents_orders",
        sa.Column("value_vat_euro", sa.Numeric(12, 2), nullable=True),
    )
    op.add_column(
        "documents_orders",
        sa.Column("value_gross_euro", sa.Numeric(12, 2), nullable=True),
    )
    op.create_index(
        "ix_documents_orders_project_number",
        "documents_orders",
        ["project_number"],
        unique=False,
    )
    op.create_index(
        "ix_documents_orders_direction",
        "documents_orders",
        ["direction"],
        unique=False,
    )

    op.create_table(
        "documents_order_lines",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("line_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("position", sa.String(length=32), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("quantity", sa.Numeric(14, 3), nullable=True),
        sa.Column("unit", sa.String(length=32), nullable=True),
        sa.Column("delivery_date", sa.Date(), nullable=True),
        sa.Column("unit_price", sa.Numeric(14, 2), nullable=True),
        sa.Column("total_price", sa.Numeric(14, 2), nullable=True),
        sa.Column("subunternehmer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("extraction_source", sa.String(length=32), nullable=True),
        sa.Column("confidence", sa.Numeric(5, 2), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.TIMESTAMP(), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.TIMESTAMP(), nullable=True),
    )
    op.create_index(
        "ix_documents_order_lines_order_id",
        "documents_order_lines",
        ["order_id"],
        unique=False,
    )
    op.create_index(
        "ix_documents_order_lines_order_line",
        "documents_order_lines",
        ["order_id", "line_no"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_documents_order_lines_order_line", table_name="documents_order_lines")
    op.drop_index("ix_documents_order_lines_order_id", table_name="documents_order_lines")
    op.drop_table("documents_order_lines")
    op.drop_index("ix_documents_orders_direction", table_name="documents_orders")
    op.drop_index("ix_documents_orders_project_number", table_name="documents_orders")
    op.drop_column("documents_orders", "value_gross_euro")
    op.drop_column("documents_orders", "value_vat_euro")
    op.drop_column("documents_orders", "value_vat_percent")
    op.drop_column("documents_orders", "value_net_euro")
    op.drop_column("documents_orders", "direction")
    op.drop_column("documents_orders", "project_number")
