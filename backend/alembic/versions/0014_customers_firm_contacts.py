"""Refactor customers to firm fields and add customer_contacts.

Revision ID: 0014_customers_firm_contacts
Revises: 0014_contractor_company_field
Create Date: 2026-05-14
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0014_customers_firm_contacts"
down_revision: Union[str, Sequence[str], None] = "0014_contractor_company_field"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("customers", sa.Column("company_name", sa.String(length=255), nullable=True))
    op.add_column("customers", sa.Column("company_name_normalized", sa.String(length=255), nullable=True))
    op.add_column("customers", sa.Column("street", sa.Text(), nullable=True))
    op.add_column("customers", sa.Column("house_number", sa.String(length=32), nullable=True))
    op.add_column("customers", sa.Column("postal_code", sa.String(length=32), nullable=True))
    op.add_column("customers", sa.Column("city", sa.String(length=128), nullable=True))
    op.add_column(
        "customers",
        sa.Column("country", sa.String(length=128), nullable=False, server_default="Deutschland"),
    )

    op.execute(sa.text("UPDATE customers SET company_name = name WHERE company_name IS NULL"))
    op.execute(
        sa.text(
            "UPDATE customers SET company_name_normalized = name_normalized WHERE company_name_normalized IS NULL"
        )
    )

    op.alter_column("customers", "company_name", existing_type=sa.String(length=255), nullable=False)
    op.alter_column(
        "customers",
        "company_name_normalized",
        existing_type=sa.String(length=255),
        nullable=False,
    )

    op.drop_index("ix_customers_name_normalized", table_name="customers")
    op.create_index(
        "ix_customers_company_name_normalized",
        "customers",
        ["company_name_normalized"],
        unique=False,
    )

    op.drop_column("customers", "name")
    op.drop_column("customers", "name_normalized")
    op.drop_column("customers", "billing_address")
    op.drop_column("customers", "contact_name")
    op.drop_column("customers", "email")
    op.drop_column("customers", "phone")

    op.create_table(
        "customer_contacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("customers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("first_name", sa.String(length=255), nullable=True),
        sa.Column("last_name", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("phone", sa.String(length=64), nullable=True),
        sa.Column("position", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_customer_contacts_customer_id", "customer_contacts", ["customer_id"], unique=False)
    op.create_index("ix_customer_contacts_email", "customer_contacts", ["email"], unique=False)
    op.create_index(
        "ix_customer_contacts_name",
        "customer_contacts",
        ["last_name", "first_name"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_customer_contacts_name", table_name="customer_contacts")
    op.drop_index("ix_customer_contacts_email", table_name="customer_contacts")
    op.drop_index("ix_customer_contacts_customer_id", table_name="customer_contacts")
    op.drop_table("customer_contacts")

    op.add_column("customers", sa.Column("name", sa.String(length=255), nullable=True))
    op.add_column("customers", sa.Column("name_normalized", sa.String(length=255), nullable=True))
    op.add_column("customers", sa.Column("billing_address", sa.Text(), nullable=True))
    op.add_column("customers", sa.Column("contact_name", sa.String(length=255), nullable=True))
    op.add_column("customers", sa.Column("email", sa.String(length=255), nullable=True))
    op.add_column("customers", sa.Column("phone", sa.String(length=64), nullable=True))

    op.execute(sa.text("UPDATE customers SET name = company_name WHERE name IS NULL"))
    op.execute(
        sa.text("UPDATE customers SET name_normalized = company_name_normalized WHERE name_normalized IS NULL")
    )
    op.alter_column("customers", "name", existing_type=sa.String(length=255), nullable=False)
    op.alter_column("customers", "name_normalized", existing_type=sa.String(length=255), nullable=False)

    op.drop_index("ix_customers_company_name_normalized", table_name="customers")
    op.create_index("ix_customers_name_normalized", "customers", ["name_normalized"], unique=False)

    op.drop_column("customers", "company_name")
    op.drop_column("customers", "company_name_normalized")
    op.drop_column("customers", "street")
    op.drop_column("customers", "house_number")
    op.drop_column("customers", "postal_code")
    op.drop_column("customers", "city")
    op.drop_column("customers", "country")
