"""Customer stammdaten v2: customer_domain, contact fields, column order, notes HTML.

Revision ID: 0051_customer_stammdaten_v2
Revises: 0050_stage1_matching_domains
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.services.customer_notes_format import format_customer_notes_html


revision: str = "0051_customer_stammdaten_v2"
down_revision: Union[str, Sequence[str], None] = "0050_stage1_matching_domains"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CUSTOMER_FKS = (
    "billing_runs_customer_id_fkey",
    "construction_sites_customer_id_fkey",
    "customer_contacts_customer_id_fkey",
    "customer_timesheet_entries_customer_id_fkey",
)


def _migrate_notes_to_html(bind) -> None:
    for table in ("customers", "customer_contacts"):
        rows = bind.execute(sa.text(f"SELECT id, notes FROM {table} WHERE notes IS NOT NULL AND notes <> ''")).all()
        for row_id, notes in rows:
            formatted = format_customer_notes_html(notes)
            if formatted and formatted != notes:
                bind.execute(
                    sa.text(f"UPDATE {table} SET notes = :notes WHERE id = CAST(:id AS uuid)"),
                    {"id": str(row_id), "notes": formatted},
                )


def upgrade() -> None:
    bind = op.get_bind()

    for fk_name in _CUSTOMER_FKS:
        bind.execute(sa.text(f"ALTER TABLE {fk_name.split('_customer_id')[0]} DROP CONSTRAINT IF EXISTS {fk_name}"))

    op.create_table(
        "customers_v2",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("company_name", sa.String(length=255), nullable=False),
        sa.Column("company_name_normalized", sa.String(length=255), nullable=False),
        sa.Column("street", sa.Text(), nullable=True),
        sa.Column("house_number", sa.String(length=32), nullable=True),
        sa.Column("postal_code", sa.String(length=32), nullable=True),
        sa.Column("city", sa.String(length=128), nullable=True),
        sa.Column("country", sa.String(length=128), nullable=False, server_default="Deutschland"),
        sa.Column("customer_email", sa.String(length=255), nullable=True),
        sa.Column("customer_phone", sa.String(length=64), nullable=True),
        sa.Column("customer_domain", sa.String(length=255), nullable=True),
        sa.Column(
            "status",
            postgresql.ENUM(name="entity_status", create_type=False),
            nullable=False,
            server_default="active",
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )

    bind.execute(
        sa.text(
            """
            INSERT INTO customers_v2 (
                id, company_name, company_name_normalized,
                street, house_number, postal_code, city, country,
                customer_email, customer_phone, customer_domain,
                status, notes, created_at, updated_at, deleted_at
            )
            SELECT
                id, company_name, company_name_normalized,
                street, house_number, postal_code, city, country,
                NULL, NULL, email_domain,
                status, notes, created_at, updated_at, deleted_at
            FROM customers
            """
        )
    )

    op.drop_index("ix_customers_company_name_normalized", table_name="customers")
    op.drop_table("customers")
    op.rename_table("customers_v2", "customers")
    op.create_index(
        "ix_customers_company_name_normalized",
        "customers",
        ["company_name_normalized"],
        unique=False,
    )

    bind.execute(
        sa.text(
            "ALTER TABLE customer_contacts ADD CONSTRAINT customer_contacts_customer_id_fkey "
            "FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE"
        )
    )
    bind.execute(
        sa.text(
            "ALTER TABLE billing_runs ADD CONSTRAINT billing_runs_customer_id_fkey "
            "FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE RESTRICT"
        )
    )
    bind.execute(
        sa.text(
            "ALTER TABLE construction_sites ADD CONSTRAINT construction_sites_customer_id_fkey "
            "FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE RESTRICT"
        )
    )
    bind.execute(
        sa.text(
            "ALTER TABLE customer_timesheet_entries ADD CONSTRAINT customer_timesheet_entries_customer_id_fkey "
            "FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE RESTRICT"
        )
    )

    _migrate_notes_to_html(bind)


def downgrade() -> None:
    bind = op.get_bind()

    for fk_name in _CUSTOMER_FKS:
        bind.execute(sa.text(f"ALTER TABLE {fk_name.split('_customer_id')[0]} DROP CONSTRAINT IF EXISTS {fk_name}"))

    op.create_table(
        "customers_v2",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("company_name", sa.String(length=255), nullable=False),
        sa.Column("company_name_normalized", sa.String(length=255), nullable=False),
        sa.Column("street", sa.Text(), nullable=True),
        sa.Column("house_number", sa.String(length=32), nullable=True),
        sa.Column("postal_code", sa.String(length=32), nullable=True),
        sa.Column("city", sa.String(length=128), nullable=True),
        sa.Column("country", sa.String(length=128), nullable=False, server_default="Deutschland"),
        sa.Column(
            "status",
            postgresql.ENUM(name="entity_status", create_type=False),
            nullable=False,
            server_default="active",
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("email_domain", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )

    bind.execute(
        sa.text(
            """
            INSERT INTO customers_v2 (
                id, company_name, company_name_normalized,
                street, house_number, postal_code, city, country,
                status, notes, email_domain, created_at, updated_at, deleted_at
            )
            SELECT
                id, company_name, company_name_normalized,
                street, house_number, postal_code, city, country,
                status, notes, customer_domain, created_at, updated_at, deleted_at
            FROM customers
            """
        )
    )

    op.drop_index("ix_customers_company_name_normalized", table_name="customers")
    op.drop_table("customers")
    op.rename_table("customers_v2", "customers")
    op.create_index(
        "ix_customers_company_name_normalized",
        "customers",
        ["company_name_normalized"],
        unique=False,
    )

    bind.execute(
        sa.text(
            "ALTER TABLE customer_contacts ADD CONSTRAINT customer_contacts_customer_id_fkey "
            "FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE"
        )
    )
    bind.execute(
        sa.text(
            "ALTER TABLE billing_runs ADD CONSTRAINT billing_runs_customer_id_fkey "
            "FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE RESTRICT"
        )
    )
    bind.execute(
        sa.text(
            "ALTER TABLE construction_sites ADD CONSTRAINT construction_sites_customer_id_fkey "
            "FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE RESTRICT"
        )
    )
    bind.execute(
        sa.text(
            "ALTER TABLE customer_timesheet_entries ADD CONSTRAINT customer_timesheet_entries_customer_id_fkey "
            "FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE RESTRICT"
        )
    )
