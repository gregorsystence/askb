"""Initial ASKB schema: all System A + System B tables, enums, indexes.

Revision ID: 0001_init
Revises:
Create Date: 2026-05-13
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0001_init"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


USER_ROLE = ("admin", "readonly")
ENTITY_STATUS = ("active", "inactive", "unconfirmed")
DOCUMENT_TYPE_CODE = (
    "a1",
    "forklift_license",
    "welder_pass",
    "lift_platform_license",
    "insurance",
    "contract",
    "purchase_order",
    "subcontractor_invoice",
    "customer_timesheet",
    "subcontractor_timesheet",
    "supplier_invoice",
    "other_proof",
    "other",
)
DOCUMENT_SOURCE = ("upload", "email", "sharepoint", "csv_import")
DOCUMENT_STATUS = ("uploaded", "assigned", "expired", "invalid")
OWNER_KIND = ("contractor", "customer", "site", "supplier", "billing_run", "none")
REVIEW_STATUS = (
    "imported",
    "extracted",
    "classified",
    "matched",
    "ambiguous",
    "missing_context",
    "validated",
    "rejected",
)
BILLING_RUN_STATUS = (
    "draft",
    "files_attached",
    "imported",
    "checked",
    "review_required",
    "approved",
    "invoice_generated",
    "completed",
)
BILLING_FILE_ROLE = (
    "customer_timesheet",
    "subcontractor_invoice",
    "subcontractor_timesheet",
    "attachment",
)
BILLING_RESULT_CODE = ("ok", "diff", "missing_customer", "missing_contractor", "ambiguous")
MATCH_STATUS = (
    "matched",
    "suggested",
    "ambiguous",
    "new_candidate",
    "missing_context",
    "rejected",
    "validated",
)
IMPORT_KIND = (
    "csv_customers",
    "csv_contractors",
    "csv_sites",
    "csv_timesheet",
    "email",
    "sharepoint",
    "upload",
)
IMPORT_BATCH_STATUS = ("pending", "previewing", "confirmed", "rejected")
REVIEW_TASK_KIND = (
    "new_contractor",
    "unclear_document",
    "missing_site",
    "missing_license",
    "hours_diff",
    "missing_subcontractor_invoice",
    "missing_customer_hours",
    "unknown_invoice",
)
REVIEW_TASK_STATUS = ("open", "in_progress", "done", "dismissed")
AUDIT_SOURCE = ("ui", "import", "api", "job")


ALL_ENUMS = [
    ("user_role", USER_ROLE),
    ("entity_status", ENTITY_STATUS),
    ("document_type_code", DOCUMENT_TYPE_CODE),
    ("document_source", DOCUMENT_SOURCE),
    ("document_status", DOCUMENT_STATUS),
    ("owner_kind", OWNER_KIND),
    ("review_status", REVIEW_STATUS),
    ("billing_run_status", BILLING_RUN_STATUS),
    ("billing_file_role", BILLING_FILE_ROLE),
    ("billing_result_code", BILLING_RESULT_CODE),
    ("match_status", MATCH_STATUS),
    ("import_kind", IMPORT_KIND),
    ("import_batch_status", IMPORT_BATCH_STATUS),
    ("review_task_kind", REVIEW_TASK_KIND),
    ("review_task_status", REVIEW_TASK_STATUS),
    ("audit_source", AUDIT_SOURCE),
]


def _enum(name: str) -> postgresql.ENUM:
    """Reference an existing enum without re-creating it."""
    values = dict(ALL_ENUMS)[name]
    return postgresql.ENUM(*values, name=name, create_type=False)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto;")

    bind = op.get_bind()
    for name, values in ALL_ENUMS:
        postgresql.ENUM(*values, name=name).create(bind, checkfirst=True)

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(255), nullable=False),
        sa.Column("role", _enum("user_role"), nullable=False, server_default="admin"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "refresh_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("jti", sa.String(64), nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_refresh_tokens_jti", "refresh_tokens", ["jti"], unique=True)
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"])
    op.create_index("ix_refresh_tokens_user_active", "refresh_tokens", ["user_id", "expires_at"])

    op.create_table(
        "customers",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("name_normalized", sa.String(255), nullable=False),
        sa.Column("billing_address", sa.Text(), nullable=True),
        sa.Column("contact_name", sa.String(255), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("phone", sa.String(64), nullable=True),
        sa.Column("status", _enum("entity_status"), nullable=False, server_default="active"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_customers_name_normalized", "customers", ["name_normalized"])

    op.create_table(
        "construction_sites",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("name_normalized", sa.String(255), nullable=False),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("project_code", sa.String(64), nullable=True),
        sa.Column("status", _enum("entity_status"), nullable=False, server_default="active"),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_construction_sites_customer_id", "construction_sites", ["customer_id"])
    op.create_index("ix_construction_sites_name_normalized", "construction_sites", ["name_normalized"])

    op.create_table(
        "contractors",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("name_normalized", sa.String(255), nullable=False),
        sa.Column("contact_name", sa.String(255), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("phone", sa.String(64), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("status", _enum("entity_status"), nullable=False, server_default="active"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("default_hourly_rate", sa.Numeric(10, 2), nullable=True),
        sa.Column("contract_no_de", sa.String(64), nullable=True),
        sa.Column("contract_no_pl", sa.String(64), nullable=True),
        sa.Column("tax_id_pl_nip", sa.String(32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_contractors_name_normalized", "contractors", ["name_normalized"])

    op.create_table(
        "suppliers",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("name_normalized", sa.String(255), nullable=False),
        sa.Column("category", sa.String(128), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("status", _enum("entity_status"), nullable=False, server_default="active"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_suppliers_name_normalized", "suppliers", ["name_normalized"])

    op.create_table(
        "document_types",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("code", _enum("document_type_code"), nullable=False, unique=True),
        sa.Column("label_de", sa.String(128), nullable=False),
        sa.Column("has_expiry", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_mandatory_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "contractor_document_requirements",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column(
            "contractor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("contractors.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_type_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("document_types.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("is_mandatory", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "contractor_id",
            "document_type_id",
            name="uq_contractor_document_requirements",
        ),
    )

    op.create_table(
        "documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column(
            "document_type_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("document_types.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("file_path", sa.String(1024), nullable=False),
        sa.Column("original_filename", sa.String(512), nullable=False),
        sa.Column("mime_type", sa.String(128), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("source", _enum("document_source"), nullable=False, server_default="upload"),
        sa.Column("owner_kind", _enum("owner_kind"), nullable=False, server_default="none"),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("reference_no", sa.String(128), nullable=True),
        sa.Column("status", _enum("document_status"), nullable=False, server_default="uploaded"),
        sa.Column("review_status", _enum("review_status"), nullable=False, server_default="imported"),
        sa.Column(
            "uploaded_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_documents_owner", "documents", ["owner_kind", "owner_id"])
    op.create_index("ix_documents_type_expiry", "documents", ["document_type_id", "valid_until"])

    op.create_table(
        "billing_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("status", _enum("billing_run_status"), nullable=False, server_default="draft"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "approved_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invoice_generated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "customer_id",
            "period_start",
            "period_end",
            name="uq_billing_run_customer_period",
        ),
    )
    op.create_index("ix_billing_runs_customer_period", "billing_runs", ["customer_id", "period_start"])

    op.create_table(
        "billing_run_files",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column(
            "billing_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("billing_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("role", _enum("billing_file_role"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_billing_run_files_billing_run_id", "billing_run_files", ["billing_run_id"])

    op.create_table(
        "billing_run_results",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column(
            "billing_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("billing_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "contractor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("contractors.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "site_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("construction_sites.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("customer_hours", sa.Numeric(6, 2), nullable=True),
        sa.Column("contractor_hours", sa.Numeric(6, 2), nullable=True),
        sa.Column(
            "diff",
            sa.Numeric(6, 2),
            sa.Computed("COALESCE(contractor_hours, 0) - COALESCE(customer_hours, 0)", persisted=True),
            nullable=True,
        ),
        sa.Column("result_code", _enum("billing_result_code"), nullable=False, server_default="ok"),
        sa.Column("notes", sa.String(512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_billing_run_results_billing_run_id", "billing_run_results", ["billing_run_id"])

    op.create_table(
        "customer_timesheet_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column(
            "billing_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("billing_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "contractor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("contractors.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "site_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("construction_sites.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("hours", sa.Numeric(6, 2), nullable=False),
        sa.Column("activity", sa.String(255), nullable=True),
        sa.Column(
            "source_document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("review_status", _enum("review_status"), nullable=False, server_default="imported"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "ix_customer_timesheet_entries_billing_run_id",
        "customer_timesheet_entries",
        ["billing_run_id"],
    )
    op.create_index(
        "ix_customer_timesheet_entries_lookup",
        "customer_timesheet_entries",
        ["billing_run_id", "contractor_id", "work_date"],
    )

    op.create_table(
        "subcontractor_invoice_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column(
            "billing_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("billing_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "contractor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("contractors.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "site_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("construction_sites.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("invoice_no", sa.String(128), nullable=True),
        sa.Column("invoice_date", sa.Date(), nullable=True),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column("work_date", sa.Date(), nullable=True),
        sa.Column("hours", sa.Numeric(6, 2), nullable=True),
        sa.Column("hourly_rate", sa.Numeric(10, 2), nullable=True),
        sa.Column("line_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("currency", sa.CHAR(3), nullable=False, server_default="EUR"),
        sa.Column(
            "source_document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("review_status", _enum("review_status"), nullable=False, server_default="imported"),
        sa.Column("match_status", _enum("match_status"), nullable=False, server_default="suggested"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "ix_subcontractor_invoice_entries_billing_run_id",
        "subcontractor_invoice_entries",
        ["billing_run_id"],
    )
    op.create_index(
        "ix_subcontractor_invoice_entries_lookup",
        "subcontractor_invoice_entries",
        ["billing_run_id", "contractor_id", "work_date"],
    )

    op.create_table(
        "import_batches",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("kind", _enum("import_kind"), nullable=False),
        sa.Column("source_label", sa.String(255), nullable=True),
        sa.Column(
            "started_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", _enum("import_batch_status"), nullable=False, server_default="pending"),
        sa.Column("notes", sa.String(1024), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "import_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column(
            "batch_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("import_batches.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("raw_payload", postgresql.JSONB(), nullable=True),
        sa.Column("extracted", postgresql.JSONB(), nullable=True),
        sa.Column("target_entity", sa.String(64), nullable=True),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("review_status", _enum("review_status"), nullable=False, server_default="imported"),
        sa.Column("conflict_reason", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_import_items_batch_id", "import_items", ["batch_id"])

    op.create_table(
        "review_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("kind", _enum("review_task_kind"), nullable=False),
        sa.Column("related_kind", sa.String(64), nullable=True),
        sa.Column("related_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=True),
        sa.Column(
            "assigned_to",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", _enum("review_task_status"), nullable=False, server_default="open"),
        sa.Column("confidence", sa.Numeric(5, 2), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "resolved_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "audit_log",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("entity_kind", sa.String(64), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("field", sa.String(128), nullable=True),
        sa.Column("old_value", postgresql.JSONB(), nullable=True),
        sa.Column("new_value", postgresql.JSONB(), nullable=True),
        sa.Column("source", _enum("audit_source"), nullable=False, server_default="ui"),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_audit_log_entity", "audit_log", ["entity_kind", "entity_id", "occurred_at"])


def downgrade() -> None:
    op.drop_index("ix_audit_log_entity", table_name="audit_log")
    op.drop_table("audit_log")
    op.drop_table("review_tasks")
    op.drop_index("ix_import_items_batch_id", table_name="import_items")
    op.drop_table("import_items")
    op.drop_table("import_batches")
    op.drop_index("ix_subcontractor_invoice_entries_lookup", table_name="subcontractor_invoice_entries")
    op.drop_index("ix_subcontractor_invoice_entries_billing_run_id", table_name="subcontractor_invoice_entries")
    op.drop_table("subcontractor_invoice_entries")
    op.drop_index("ix_customer_timesheet_entries_lookup", table_name="customer_timesheet_entries")
    op.drop_index("ix_customer_timesheet_entries_billing_run_id", table_name="customer_timesheet_entries")
    op.drop_table("customer_timesheet_entries")
    op.drop_index("ix_billing_run_results_billing_run_id", table_name="billing_run_results")
    op.drop_table("billing_run_results")
    op.drop_index("ix_billing_run_files_billing_run_id", table_name="billing_run_files")
    op.drop_table("billing_run_files")
    op.drop_index("ix_billing_runs_customer_period", table_name="billing_runs")
    op.drop_table("billing_runs")
    op.drop_index("ix_documents_type_expiry", table_name="documents")
    op.drop_index("ix_documents_owner", table_name="documents")
    op.drop_table("documents")
    op.drop_table("contractor_document_requirements")
    op.drop_table("document_types")
    op.drop_index("ix_suppliers_name_normalized", table_name="suppliers")
    op.drop_table("suppliers")
    op.drop_index("ix_contractors_name_normalized", table_name="contractors")
    op.drop_table("contractors")
    op.drop_index("ix_construction_sites_name_normalized", table_name="construction_sites")
    op.drop_index("ix_construction_sites_customer_id", table_name="construction_sites")
    op.drop_table("construction_sites")
    op.drop_index("ix_customers_name_normalized", table_name="customers")
    op.drop_table("customers")
    op.drop_index("ix_refresh_tokens_user_active", table_name="refresh_tokens")
    op.drop_index("ix_refresh_tokens_user_id", table_name="refresh_tokens")
    op.drop_index("ix_refresh_tokens_jti", table_name="refresh_tokens")
    op.drop_table("refresh_tokens")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")

    bind = op.get_bind()
    for name, _values in reversed(ALL_ENUMS):
        postgresql.ENUM(name=name).drop(bind, checkfirst=True)
