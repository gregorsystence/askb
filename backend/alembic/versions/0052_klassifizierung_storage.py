"""Klassifizierung storage tables: source_* columns, typed document tables, contractor_contacts.

Revision ID: 0052_klassifizierung_storage
Revises: 0051_customer_stammdaten_v2
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


revision: str = "0052_klassifizierung_storage"
down_revision: Union[str, Sequence[str], None] = "0051_customer_stammdaten_v2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, col: str) -> bool:
    bind = op.get_bind()
    insp = inspect(bind)
    return any(c.get("name") == col for c in insp.get_columns(table))


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    if not _has_column(table, str(column.name)):
        op.add_column(table, column)


def _common_file_columns() -> list[sa.Column]:
    return [
        sa.Column("storage_data_table", sa.String(length=64), nullable=False),
        sa.Column("file_path", sa.String(length=1024), nullable=True),
        sa.Column("original_filename", sa.String(length=512), nullable=True),
        sa.Column("new_filename", sa.String(length=512), nullable=True),
        sa.Column("mime_type", sa.String(length=128), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("source_file_path", sa.String(length=1024), nullable=True),
        sa.Column("source_original_filename", sa.String(length=512), nullable=True),
        sa.Column("source_mime_type", sa.String(length=128), nullable=True),
        sa.Column("sender_type", sa.String(length=32), nullable=True),
        sa.Column("sender_reference_id", sa.String(length=64), nullable=True),
        sa.Column("mandant_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("document_text_original", sa.Text(), nullable=True),
        sa.Column("document_text_german", sa.Text(), nullable=True),
        sa.Column("source_stage_item_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source_email_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("mailbox", sa.String(length=255), nullable=True),
        sa.Column("message_id_o365", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    bind = op.get_bind()

    for table in ("documents_invoices", "documents"):
        _add_column_if_missing(table, sa.Column("source_file_path", sa.String(length=1024), nullable=True))
        _add_column_if_missing(table, sa.Column("source_original_filename", sa.String(length=512), nullable=True))
        _add_column_if_missing(table, sa.Column("source_mime_type", sa.String(length=128), nullable=True))

    op.create_table(
        "contractor_contacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("contractor_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("first_name", sa.String(length=255), nullable=True),
        sa.Column("last_name", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("phone", sa.String(length=64), nullable=True),
        sa.Column("position", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["contractor_id"], ["contractors.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_contractor_contacts_contractor_id", "contractor_contacts", ["contractor_id"], unique=False)
    op.create_index("ix_contractor_contacts_name", "contractor_contacts", ["last_name", "first_name"], unique=False)
    op.create_index("ix_contractor_contacts_email", "contractor_contacts", ["email"], unique=False)

    timesheet_cols = _common_file_columns()
    timesheet_cols[0] = sa.Column(
        "storage_data_table",
        sa.String(length=64),
        nullable=False,
        server_default="documents_timesheets",
    )
    timesheet_cols.extend(
        [
            sa.Column("period_start", sa.Date(), nullable=True),
            sa.Column("period_end", sa.Date(), nullable=True),
            sa.Column("hours_total", sa.Numeric(10, 2), nullable=True),
            sa.Column("worker_name", sa.String(length=255), nullable=True),
        ]
    )
    op.create_table(
        "documents_timesheets",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        *timesheet_cols,
        sa.ForeignKeyConstraint(["source_email_id"], ["documents_emails.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_documents_timesheets_storage_data_table", "documents_timesheets", ["storage_data_table"], unique=False)
    op.create_index("ix_documents_timesheets_content_hash", "documents_timesheets", ["content_hash"], unique=False)
    op.create_index("ix_documents_timesheets_sender_type", "documents_timesheets", ["sender_type"], unique=False)
    op.create_index("ix_documents_timesheets_sender_reference_id", "documents_timesheets", ["sender_reference_id"], unique=False)
    op.create_index("ix_documents_timesheets_mandant_id", "documents_timesheets", ["mandant_id"], unique=False)
    op.create_index("ix_documents_timesheets_source_stage_item_id", "documents_timesheets", ["source_stage_item_id"], unique=False)
    op.create_index("ix_documents_timesheets_source_email_id", "documents_timesheets", ["source_email_id"], unique=False)
    op.create_index("ix_documents_timesheets_mailbox", "documents_timesheets", ["mailbox"], unique=False)
    op.create_index("ix_documents_timesheets_message_id_o365", "documents_timesheets", ["message_id_o365"], unique=False)
    op.create_index(
        "ix_documents_timesheets_mailbox_message",
        "documents_timesheets",
        ["mailbox", "message_id_o365"],
        unique=False,
    )

    contract_cols = _common_file_columns()
    contract_cols[0] = sa.Column(
        "storage_data_table",
        sa.String(length=64),
        nullable=False,
        server_default="documents_contracts",
    )
    contract_cols.extend(
        [
            sa.Column("contract_number", sa.String(length=128), nullable=True),
            sa.Column("contract_part", sa.String(length=255), nullable=True),
            sa.Column("contract_date", sa.Date(), nullable=True),
        ]
    )
    op.create_table(
        "documents_contracts",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        *contract_cols,
        sa.ForeignKeyConstraint(["source_email_id"], ["documents_emails.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_documents_contracts_storage_data_table", "documents_contracts", ["storage_data_table"], unique=False)
    op.create_index("ix_documents_contracts_content_hash", "documents_contracts", ["content_hash"], unique=False)
    op.create_index("ix_documents_contracts_contract_number", "documents_contracts", ["contract_number"], unique=False)
    op.create_index("ix_documents_contracts_sender_type", "documents_contracts", ["sender_type"], unique=False)
    op.create_index("ix_documents_contracts_sender_reference_id", "documents_contracts", ["sender_reference_id"], unique=False)
    op.create_index("ix_documents_contracts_mandant_id", "documents_contracts", ["mandant_id"], unique=False)
    op.create_index("ix_documents_contracts_source_stage_item_id", "documents_contracts", ["source_stage_item_id"], unique=False)
    op.create_index("ix_documents_contracts_source_email_id", "documents_contracts", ["source_email_id"], unique=False)
    op.create_index("ix_documents_contracts_mailbox", "documents_contracts", ["mailbox"], unique=False)
    op.create_index("ix_documents_contracts_message_id_o365", "documents_contracts", ["message_id_o365"], unique=False)
    op.create_index(
        "ix_documents_contracts_mailbox_message",
        "documents_contracts",
        ["mailbox", "message_id_o365"],
        unique=False,
    )

    order_cols = _common_file_columns()
    order_cols[0] = sa.Column(
        "storage_data_table",
        sa.String(length=64),
        nullable=False,
        server_default="documents_orders",
    )
    order_cols.extend(
        [
            sa.Column("order_number", sa.String(length=128), nullable=True),
            sa.Column("order_date", sa.Date(), nullable=True),
        ]
    )
    op.create_table(
        "documents_orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        *order_cols,
        sa.ForeignKeyConstraint(["source_email_id"], ["documents_emails.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_documents_orders_storage_data_table", "documents_orders", ["storage_data_table"], unique=False)
    op.create_index("ix_documents_orders_content_hash", "documents_orders", ["content_hash"], unique=False)
    op.create_index("ix_documents_orders_order_number", "documents_orders", ["order_number"], unique=False)
    op.create_index("ix_documents_orders_sender_type", "documents_orders", ["sender_type"], unique=False)
    op.create_index("ix_documents_orders_sender_reference_id", "documents_orders", ["sender_reference_id"], unique=False)
    op.create_index("ix_documents_orders_mandant_id", "documents_orders", ["mandant_id"], unique=False)
    op.create_index("ix_documents_orders_source_stage_item_id", "documents_orders", ["source_stage_item_id"], unique=False)
    op.create_index("ix_documents_orders_source_email_id", "documents_orders", ["source_email_id"], unique=False)
    op.create_index("ix_documents_orders_mailbox", "documents_orders", ["mailbox"], unique=False)
    op.create_index("ix_documents_orders_message_id_o365", "documents_orders", ["message_id_o365"], unique=False)
    op.create_index(
        "ix_documents_orders_mailbox_message",
        "documents_orders",
        ["mailbox", "message_id_o365"],
        unique=False,
    )

    bind.execute(
        sa.text(
            """
            UPDATE document_types
            SET storage_data_table = 'documents_timesheets'
            WHERE code IN ('subcontractor_timesheet', 'customer_timesheet')
            """
        )
    )
    bind.execute(
        sa.text(
            """
            UPDATE document_types
            SET storage_data_table = 'documents_contracts'
            WHERE code = 'contract'
            """
        )
    )
    bind.execute(
        sa.text(
            """
            UPDATE document_types
            SET storage_data_table = 'documents_orders'
            WHERE code = 'purchase_order'
            """
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            UPDATE document_types
            SET storage_data_table = COALESCE(storage_target_table, 'documents')
            WHERE code IN ('subcontractor_timesheet', 'customer_timesheet', 'contract', 'purchase_order')
            """
        )
    )

    op.drop_index("ix_documents_orders_mailbox_message", table_name="documents_orders")
    op.drop_index("ix_documents_orders_message_id_o365", table_name="documents_orders")
    op.drop_index("ix_documents_orders_mailbox", table_name="documents_orders")
    op.drop_index("ix_documents_orders_source_email_id", table_name="documents_orders")
    op.drop_index("ix_documents_orders_source_stage_item_id", table_name="documents_orders")
    op.drop_index("ix_documents_orders_mandant_id", table_name="documents_orders")
    op.drop_index("ix_documents_orders_sender_reference_id", table_name="documents_orders")
    op.drop_index("ix_documents_orders_sender_type", table_name="documents_orders")
    op.drop_index("ix_documents_orders_order_number", table_name="documents_orders")
    op.drop_index("ix_documents_orders_content_hash", table_name="documents_orders")
    op.drop_index("ix_documents_orders_storage_data_table", table_name="documents_orders")
    op.drop_table("documents_orders")

    op.drop_index("ix_documents_contracts_mailbox_message", table_name="documents_contracts")
    op.drop_index("ix_documents_contracts_message_id_o365", table_name="documents_contracts")
    op.drop_index("ix_documents_contracts_mailbox", table_name="documents_contracts")
    op.drop_index("ix_documents_contracts_source_email_id", table_name="documents_contracts")
    op.drop_index("ix_documents_contracts_source_stage_item_id", table_name="documents_contracts")
    op.drop_index("ix_documents_contracts_mandant_id", table_name="documents_contracts")
    op.drop_index("ix_documents_contracts_sender_reference_id", table_name="documents_contracts")
    op.drop_index("ix_documents_contracts_sender_type", table_name="documents_contracts")
    op.drop_index("ix_documents_contracts_contract_number", table_name="documents_contracts")
    op.drop_index("ix_documents_contracts_content_hash", table_name="documents_contracts")
    op.drop_index("ix_documents_contracts_storage_data_table", table_name="documents_contracts")
    op.drop_table("documents_contracts")

    op.drop_index("ix_documents_timesheets_mailbox_message", table_name="documents_timesheets")
    op.drop_index("ix_documents_timesheets_message_id_o365", table_name="documents_timesheets")
    op.drop_index("ix_documents_timesheets_mailbox", table_name="documents_timesheets")
    op.drop_index("ix_documents_timesheets_source_email_id", table_name="documents_timesheets")
    op.drop_index("ix_documents_timesheets_source_stage_item_id", table_name="documents_timesheets")
    op.drop_index("ix_documents_timesheets_mandant_id", table_name="documents_timesheets")
    op.drop_index("ix_documents_timesheets_sender_reference_id", table_name="documents_timesheets")
    op.drop_index("ix_documents_timesheets_sender_type", table_name="documents_timesheets")
    op.drop_index("ix_documents_timesheets_content_hash", table_name="documents_timesheets")
    op.drop_index("ix_documents_timesheets_storage_data_table", table_name="documents_timesheets")
    op.drop_table("documents_timesheets")

    op.drop_index("ix_contractor_contacts_email", table_name="contractor_contacts")
    op.drop_index("ix_contractor_contacts_name", table_name="contractor_contacts")
    op.drop_index("ix_contractor_contacts_contractor_id", table_name="contractor_contacts")
    op.drop_table("contractor_contacts")

    for table in ("documents_invoices", "documents"):
        if _has_column(table, "source_mime_type"):
            op.drop_column(table, "source_mime_type")
        if _has_column(table, "source_original_filename"):
            op.drop_column(table, "source_original_filename")
        if _has_column(table, "source_file_path"):
            op.drop_column(table, "source_file_path")
