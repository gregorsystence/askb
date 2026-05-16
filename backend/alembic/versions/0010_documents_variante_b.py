"""Variante B: multi-page document grouping, audit fields and translation cache.

Revision ID: 0010_documents_variante_b
Revises: 0009_documents_content_hash
Create Date: 2026-05-13
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0010_documents_variante_b"
down_revision: Union[str, Sequence[str], None] = "0009_documents_content_hash"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("document_group_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column("documents", sa.Column("page_index", sa.Integer(), nullable=True))
    op.add_column("documents", sa.Column("page_count", sa.Integer(), nullable=True))
    op.add_column(
        "documents",
        sa.Column(
            "import_item_id",
            sa.dialects.postgresql.UUID(as_uuid=True),
            sa.ForeignKey("import_items.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("documents", sa.Column("ocr_text", sa.Text(), nullable=True))
    op.add_column("documents", sa.Column("translation_text_de", sa.Text(), nullable=True))

    op.create_index(
        "ix_documents_group",
        "documents",
        ["document_group_id"],
        unique=False,
    )

    op.drop_index("ux_documents_content_hash", table_name="documents")
    op.create_index(
        "ix_documents_content_hash",
        "documents",
        ["content_hash"],
        unique=False,
    )

    seed_sql = """
    INSERT INTO document_types (id, code, label_de, has_expiry, is_mandatory_default, created_at, updated_at)
    SELECT gen_random_uuid(), v.code::document_type_code, v.label_de, v.has_expiry, v.is_mandatory_default, now(), now()
    FROM (VALUES
        ('a1', 'A1 Bescheinigung', true, true),
        ('forklift_license', 'Staplerschein', true, false),
        ('welder_pass', 'Schweisserpass', true, false),
        ('lift_platform_license', 'Hebebuehnenschein', true, false),
        ('insurance', 'Versicherung', true, true),
        ('contract', 'Vertrag', false, false),
        ('purchase_order', 'Bestellung', false, false),
        ('subcontractor_invoice', 'Nachunternehmerrechnung', false, false),
        ('customer_timesheet', 'Kunden-Stundenzettel', false, false),
        ('subcontractor_timesheet', 'NU-Stundenzettel', false, false),
        ('supplier_invoice', 'Lieferantenrechnung', false, false),
        ('other_proof', 'Sonstiger Nachweis', false, false),
        ('other', 'Sonstiges', false, false)
    ) AS v(code, label_de, has_expiry, is_mandatory_default)
    WHERE NOT EXISTS (
        SELECT 1 FROM document_types dt WHERE dt.code = v.code::document_type_code
    );
    """
    op.execute(seed_sql)


def downgrade() -> None:
    op.drop_index("ix_documents_content_hash", table_name="documents")
    op.create_index(
        "ux_documents_content_hash",
        "documents",
        ["content_hash"],
        unique=True,
    )

    op.drop_index("ix_documents_group", table_name="documents")
    op.drop_column("documents", "translation_text_de")
    op.drop_column("documents", "ocr_text")
    op.drop_column("documents", "import_item_id")
    op.drop_column("documents", "page_count")
    op.drop_column("documents", "page_index")
    op.drop_column("documents", "document_group_id")
