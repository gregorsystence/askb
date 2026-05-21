"""document_ocr_cache + document_reclassify_audit tables.

Revision ID: 0070_document_ocr_cache
Revises: 0069_contractor_photo
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0070_document_ocr_cache"
down_revision: Union[str, None] = "0069_contractor_photo"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "document_ocr_cache",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("text_original", sa.Text(), nullable=True),
        sa.Column("text_german", sa.Text(), nullable=True),
        sa.Column("extraction_source", sa.String(length=32), nullable=True),
        sa.Column("vision_flags", JSONB(), nullable=True),
        sa.Column("file_name", sa.String(length=512), nullable=True),
        sa.Column("mime_type", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("content_hash", name="uq_document_ocr_cache_content_hash"),
    )
    op.create_index("ix_document_ocr_cache_content_hash", "document_ocr_cache", ["content_hash"], unique=False)

    op.create_table(
        "document_reclassify_audit",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("scope", sa.String(length=32), nullable=False),
        sa.Column("source_id", UUID(as_uuid=True), nullable=False),
        sa.Column("target_id", UUID(as_uuid=True), nullable=True),
        sa.Column("old_document_type_code", sa.String(length=64), nullable=True),
        sa.Column("new_document_type_code", sa.String(length=64), nullable=False),
        sa.Column("user_id", UUID(as_uuid=True), nullable=True),
        sa.Column("payload_snapshot", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_document_reclassify_audit_source", "document_reclassify_audit", ["source_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_document_reclassify_audit_source", table_name="document_reclassify_audit")
    op.drop_table("document_reclassify_audit")
    op.drop_index("ix_document_ocr_cache_content_hash", table_name="document_ocr_cache")
    op.drop_table("document_ocr_cache")
