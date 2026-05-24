"""0087: banking_accounts, entity_emails, matching_rules + migrate mandant_banken."""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0087_banking_entity_matching"
down_revision: Union[str, Sequence[str], None] = "0086_ausgangsrechnung_doc_type"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "banking_accounts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("owner_kind", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.UUID(), nullable=False),
        sa.Column("blz", sa.String(length=32), nullable=True),
        sa.Column("iban", sa.String(length=64), nullable=True),
        sa.Column("bic", sa.String(length=16), nullable=True),
        sa.Column("bankname", sa.String(length=255), nullable=True),
        sa.Column("account_holder_name", sa.String(length=255), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_banking_accounts_owner", "banking_accounts", ["owner_kind", "owner_id"])
    op.create_index("ix_banking_accounts_iban", "banking_accounts", ["iban"])

    op.create_table(
        "entity_emails",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("owner_kind", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.UUID(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("use_for_matching", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_entity_emails_owner", "entity_emails", ["owner_kind", "owner_id"])
    op.create_index("ix_entity_emails_email", "entity_emails", ["email"])

    op.create_table(
        "matching_rules",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("rule_type", sa.String(length=64), nullable=False),
        sa.Column("conditions", sa.dialects.postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("actions", sa.dialects.postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("priority", sa.Integer(), nullable=False, server_default=sa.text("100")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("source", sa.String(length=32), nullable=False, server_default=sa.text("'manual'")),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_matching_rules_rule_type", "matching_rules", ["rule_type"])

    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            INSERT INTO banking_accounts (
                id, owner_kind, owner_id, blz, iban, bankname, account_holder_name, is_active, created_at, updated_at, deleted_at
            )
            SELECT
                id,
                'mandant',
                mandant_id,
                blz,
                iban,
                bankname,
                COALESCE(mandant_firma, bankname),
                bank_aktiv,
                created_at,
                updated_at,
                deleted_at
            FROM mandant_banken
            """
        )
    )

    op.drop_constraint("documents_bank_statements_bank_id_fkey", "documents_bank_statements", type_="foreignkey")
    op.create_foreign_key(
        "documents_bank_statements_bank_id_fkey",
        "documents_bank_statements",
        "banking_accounts",
        ["bank_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("documents_bank_statements_bank_id_fkey", "documents_bank_statements", type_="foreignkey")
    op.create_foreign_key(
        "documents_bank_statements_bank_id_fkey",
        "documents_bank_statements",
        "mandant_banken",
        ["bank_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.drop_table("matching_rules")
    op.drop_table("entity_emails")
    op.drop_table("banking_accounts")
