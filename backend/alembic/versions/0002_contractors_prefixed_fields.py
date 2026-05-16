"""Restructure contractors schema with prefixed fields.

Revision ID: 0002_contractors_prefixed_fields
Revises: 0001_init
Create Date: 2026-05-13
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0002_contractors_prefixed_fields"
down_revision: Union[str, Sequence[str], None] = "0001_init"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index("ix_contractors_name_normalized", table_name="contractors")

    op.alter_column("contractors", "name", new_column_name="contractor_name")
    op.alter_column("contractors", "name_normalized", new_column_name="contractor_name_normalized")
    op.alter_column("contractors", "email", new_column_name="contractor_email")
    op.alter_column("contractors", "phone", new_column_name="contractor_phone")
    op.alter_column("contractors", "address", new_column_name="contractor_street")
    op.alter_column("contractors", "notes", new_column_name="contractor_notes")
    op.alter_column(
        "contractors",
        "default_hourly_rate",
        new_column_name="contractor_default_hourly_rate",
    )
    op.alter_column(
        "contractors",
        "contract_no_de",
        new_column_name="contractor_contract_nr_germany",
    )
    op.alter_column(
        "contractors",
        "contract_no_pl",
        new_column_name="contractor_contract_number_pl",
    )
    op.alter_column(
        "contractors",
        "tax_id_pl_nip",
        new_column_name="contractor_tax_id_pl_nip",
    )

    op.add_column("contractors", sa.Column("contractor_first_name", sa.String(length=255), nullable=True))
    op.add_column("contractors", sa.Column("contractor_house_number", sa.String(length=32), nullable=True))
    op.add_column("contractors", sa.Column("contractor_postal_code", sa.String(length=32), nullable=True))
    op.add_column("contractors", sa.Column("contractor_city", sa.String(length=128), nullable=True))
    op.add_column("contractors", sa.Column("contractor_country", sa.String(length=128), nullable=True))
    op.add_column(
        "contractors",
        sa.Column(
            "contractor_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )

    op.execute(
        """
        UPDATE contractors
        SET contractor_first_name = contact_name
        WHERE contact_name IS NOT NULL
        """
    )
    op.execute(
        """
        UPDATE contractors
        SET contractor_active = CASE
            WHEN status = 'inactive' THEN FALSE
            ELSE TRUE
        END
        """
    )

    op.drop_column("contractors", "contact_name")
    op.drop_column("contractors", "status")

    op.create_index(
        "ix_contractors_contractor_name_normalized",
        "contractors",
        ["contractor_name_normalized"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_contractors_contractor_name_normalized", table_name="contractors")

    op.add_column(
        "contractors",
        sa.Column(
            "status",
            postgresql.ENUM(
                "active",
                "inactive",
                "unconfirmed",
                name="entity_status",
                create_type=False,
            ),
            nullable=False,
            server_default="active",
        ),
    )
    op.add_column("contractors", sa.Column("contact_name", sa.String(length=255), nullable=True))

    op.execute(
        """
        UPDATE contractors
        SET status = CASE
            WHEN contractor_active IS FALSE THEN 'inactive'
            ELSE 'active'
        END
        """
    )
    op.execute(
        """
        UPDATE contractors
        SET contact_name = contractor_first_name
        WHERE contractor_first_name IS NOT NULL
        """
    )

    op.drop_column("contractors", "contractor_active")
    op.drop_column("contractors", "contractor_country")
    op.drop_column("contractors", "contractor_city")
    op.drop_column("contractors", "contractor_postal_code")
    op.drop_column("contractors", "contractor_house_number")
    op.drop_column("contractors", "contractor_first_name")

    op.alter_column(
        "contractors",
        "contractor_tax_id_pl_nip",
        new_column_name="tax_id_pl_nip",
    )
    op.alter_column(
        "contractors",
        "contractor_contract_number_pl",
        new_column_name="contract_no_pl",
    )
    op.alter_column(
        "contractors",
        "contractor_contract_nr_germany",
        new_column_name="contract_no_de",
    )
    op.alter_column(
        "contractors",
        "contractor_default_hourly_rate",
        new_column_name="default_hourly_rate",
    )
    op.alter_column("contractors", "contractor_notes", new_column_name="notes")
    op.alter_column("contractors", "contractor_street", new_column_name="address")
    op.alter_column("contractors", "contractor_phone", new_column_name="phone")
    op.alter_column("contractors", "contractor_email", new_column_name="email")
    op.alter_column(
        "contractors",
        "contractor_name_normalized",
        new_column_name="name_normalized",
    )
    op.alter_column("contractors", "contractor_name", new_column_name="name")

    op.create_index("ix_contractors_name_normalized", "contractors", ["name_normalized"], unique=False)
