"""Storage paths registry + file_storage tracking.

Revision ID: 0068_storage_paths
Revises: 0067_additional_doc_types
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0068_storage_paths"
down_revision: Union[str, None] = "0067_additional_doc_types"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "storage_paths",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("logical_name", sa.String(length=64), nullable=False),
        sa.Column("document_type_code", sa.String(length=64), nullable=True),
        sa.Column("sharepoint_url", sa.Text(), nullable=True),
        sa.Column("local_path_template", sa.Text(), nullable=False),
        sa.Column("bucket", sa.String(length=32), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("logical_name"),
    )
    op.create_table(
        "file_storage",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("original_name", sa.String(length=512), nullable=True),
        sa.Column("storage_kind", sa.String(length=16), nullable=False),
        sa.Column("local_path", sa.Text(), nullable=True),
        sa.Column("sharepoint_item_id", sa.String(length=128), nullable=True),
        sa.Column("storage_path_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("document_type_code", sa.String(length=64), nullable=True),
        sa.Column("entity_kind", sa.String(length=32), nullable=True),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["storage_path_id"], ["storage_paths.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_file_storage_document_type_code", "file_storage", ["document_type_code"])
    op.create_index("ix_file_storage_entity", "file_storage", ["entity_kind", "entity_id"])

    conn = op.get_bind()
    seeds = [
        ("invoice_archive", "supplier_invoice", "{datastore_parent}/rechnungseingang/{bucket}/", None, ""),
        ("order_customer", "purchase_order", "{datastore}/bestellungen/kunde/", "kunde", ""),
        ("order_subcontractor", "purchase_order", "{datastore}/bestellungen/subunternehmer/", "subunternehmer", ""),
        ("bank_statement", "bank_statement", "{datastore}/kontoauszuege/mandant/", "mandant", ""),
        ("contract", "contract", "{datastore}/vertraege/kunde/", "kunde", ""),
        ("order_attachment", "order_attachment", "{datastore}/bestellungen/{bucket}/anhaenge/", None, ""),
        ("contract_attachment", "contract_attachment", "{datastore}/vertraege/kunde/anhaenge/", "kunde", ""),
        ("construction_plan", "construction_plan", "{datastore}/baustellenplaene/kunde/", "kunde", ""),
    ]
    for logical_name, doc_code, local_tpl, bucket, sp_url in seeds:
        conn.execute(
            sa.text(
                """
                INSERT INTO storage_paths (logical_name, document_type_code, local_path_template, bucket, sharepoint_url)
                VALUES (:logical_name, :doc_code, :local_tpl, :bucket, NULLIF(:sp_url, ''))
                ON CONFLICT (logical_name) DO NOTHING
                """
            ),
            {
                "logical_name": logical_name,
                "doc_code": doc_code,
                "local_tpl": local_tpl,
                "bucket": bucket,
                "sp_url": sp_url,
            },
        )


def downgrade() -> None:
    op.drop_index("ix_file_storage_entity", table_name="file_storage")
    op.drop_index("ix_file_storage_document_type_code", table_name="file_storage")
    op.drop_table("file_storage")
    op.drop_table("storage_paths")
