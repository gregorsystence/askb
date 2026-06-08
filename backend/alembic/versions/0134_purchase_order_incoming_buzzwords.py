"""0134 — Add incoming purchase-order classification buzzwords.

Adds doc_type_purchase_order scoring entries for incoming PO markers that are
present in Exyte/external Bestellung documents but were missing from the
doc_type_* scoring layer:
  - einkäufer / einkaeufer      (buyer field)
  - incoterms                   (delivery terms)
  - ihre lieferantennummer      (vendor reference)
  - unsere kundennummer         (customer reference)
  - zahlungsbedingungen         (payment terms)
  - bestellnummer               (order number label)
  - bestelldatum                (order date label)

These make documents like Bestellung_677113147_Erweiterung.pdf score high
enough to win over the invoice classification when text is available.
Idempotent (INSERT ... WHERE NOT EXISTS).
"""
from __future__ import annotations

import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0134_purchase_order_incoming_buzzwords"
down_revision: Union[str, Sequence[str], None] = "0133_timesheet_doctypes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_BUZZWORDS = [
    ("doc_type_purchase_order", "einkäufer",              95),
    ("doc_type_purchase_order", "einkaeufer",             95),
    ("doc_type_purchase_order", "incoterms",              92),
    ("doc_type_purchase_order", "ihre lieferantennummer", 90),
    ("doc_type_purchase_order", "unsere kundennummer",    90),
    ("doc_type_purchase_order", "zahlungsbedingungen",    85),
    ("doc_type_purchase_order", "bestellnummer",          98),
    ("doc_type_purchase_order", "bestelldatum",           88),
]


def upgrade() -> None:
    conn = op.get_bind()
    meta = sa.MetaData()
    table = sa.Table(
        "document_value_buzzwords",
        meta,
        sa.Column("id", sa.UUID, primary_key=True),
        sa.Column("field_key", sa.String),
        sa.Column("locale", sa.String),
        sa.Column("pattern", sa.String),
        sa.Column("priority", sa.Integer),
        sa.Column("is_regex", sa.Boolean),
        sa.Column("is_active", sa.Boolean),
        sa.Column("created_at", sa.DateTime),
        sa.Column("updated_at", sa.DateTime),
        sa.Column("deleted_at", sa.DateTime, nullable=True),
        autoload_with=conn,
    )
    for field_key, pattern, priority in _NEW_BUZZWORDS:
        existing = conn.execute(
            sa.select(table.c.id).where(
                table.c.field_key == field_key,
                table.c.pattern == pattern,
                table.c.deleted_at.is_(None),
            )
        ).first()
        if existing:
            continue
        conn.execute(
            table.insert().values(
                id=uuid.uuid4(),
                field_key=field_key,
                locale="de",
                pattern=pattern,
                priority=priority,
                is_regex=False,
                is_active=True,
            )
        )


def downgrade() -> None:
    conn = op.get_bind()
    meta = sa.MetaData()
    table = sa.Table(
        "document_value_buzzwords",
        meta,
        sa.Column("id", sa.UUID),
        sa.Column("field_key", sa.String),
        sa.Column("pattern", sa.String),
        sa.Column("deleted_at", sa.DateTime, nullable=True),
        autoload_with=conn,
    )
    for field_key, pattern, _ in _NEW_BUZZWORDS:
        conn.execute(
            table.delete().where(
                table.c.field_key == field_key,
                table.c.pattern == pattern,
            )
        )
