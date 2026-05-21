"""Stage-1 matching: allowed_entity_kinds, email_domain, newsletter buzzwords.

Revision ID: 0050_stage1_matching_domains
Revises: 0049_docs_inv_bb_sync_v1
Create Date: 2026-05-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0050_stage1_matching_domains"
down_revision: Union[str, Sequence[str], None] = "0049_docs_inv_bb_sync_v1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SUBUNternehmer = ["subunternehmer"]
_CUSTOMER_SIDE = ["kunde", "kundenkontakt", "mandant"]
_SUPPLIER_SIDE = ["lieferant", "lieferantenkontakt"]

_ENTITY_KIND_SEED: dict[str, list[str] | None] = {
    "emailnewsletter": None,
    "abwesenheitsnotiz": None,
    "emailcustomers": _CUSTOMER_SIDE,
    "emailsuppliers": _SUPPLIER_SIDE,
    "emailcontractors": _SUBUNternehmer,
    "subcontractor_invoice": _SUBUNternehmer,
    "supplier_invoice": _SUPPLIER_SIDE,
    "subcontractor_timesheet": _SUBUNternehmer,
    "customer_timesheet": _CUSTOMER_SIDE,
    "purchase_order": _CUSTOMER_SIDE,
    "mahnung": None,
    "bank_statement": ["mandant"],
    "contract": None,
    "other_proof": _SUBUNternehmer,
    "other": None,
    "a1": _SUBUNternehmer,
    "first_aid_certificate": _SUBUNternehmer,
    "trade_registration": _SUBUNternehmer,
    "forklift_license": _SUBUNternehmer,
    "welder_pass": _SUBUNternehmer,
    "lift_platform_license": _SUBUNternehmer,
    "insurance": _SUBUNternehmer,
    "tax_certificate": _SUBUNternehmer,
}

_NEWSLETTER_BUZZWORDS = [
    ("a1b2c3d4-0001-4000-8000-000000000001", "de", "newsletter", 400, False),
    ("a1b2c3d4-0001-4000-8000-000000000002", "en", "mailing list", 390, False),
    ("a1b2c3d4-0001-4000-8000-000000000003", "en", "email preferences", 380, False),
    ("a1b2c3d4-0001-4000-8000-000000000004", "en", "unsubscribe", 400, False),
    ("a1b2c3d4-0001-4000-8000-000000000005", "de", "abbestellen", 400, False),
    ("a1b2c3d4-0001-4000-8000-000000000006", "de", "abmelden", 390, False),
    ("a1b2c3d4-0001-4000-8000-000000000007", "de", "austragen", 380, False),
    ("a1b2c3d4-0001-4000-8000-000000000008", "en", "no-reply@", 350, False),
    ("a1b2c3d4-0001-4000-8000-000000000009", "en", "noreply@", 350, False),
    ("a1b2c3d4-0001-4000-8000-00000000000a", "en", "marketing@", 340, False),
]


def upgrade() -> None:
    op.add_column(
        "document_types",
        sa.Column("allowed_entity_kinds", postgresql.ARRAY(sa.String(length=64)), nullable=True),
    )
    op.add_column("customers", sa.Column("email_domain", sa.String(length=255), nullable=True))
    op.add_column("suppliers", sa.Column("email_domain", sa.String(length=255), nullable=True))
    op.add_column("mandants", sa.Column("email_domain", sa.String(length=255), nullable=True))

    bind = op.get_bind()
    for code, kinds in _ENTITY_KIND_SEED.items():
        if kinds is None:
            bind.execute(
                sa.text("UPDATE document_types SET allowed_entity_kinds = NULL WHERE code = :code"),
                {"code": code},
            )
        else:
            bind.execute(
                sa.text(
                    "UPDATE document_types SET allowed_entity_kinds = :kinds WHERE code = :code"
                ),
                {"code": code, "kinds": kinds},
            )

    for buzz_id, locale, pattern, priority, is_regex in _NEWSLETTER_BUZZWORDS:
        bind.execute(
            sa.text(
                """
                INSERT INTO document_value_buzzwords
                    (id, field_key, locale, pattern, priority, is_regex, is_active, created_at, updated_at)
                VALUES
                    (CAST(:id AS uuid), 'email_newsletter', :locale, :pattern, :priority, :is_regex, true, now(), now())
                ON CONFLICT (id) DO NOTHING
                """
            ),
            {
                "id": buzz_id,
                "locale": locale,
                "pattern": pattern,
                "priority": priority,
                "is_regex": is_regex,
            },
        )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text("DELETE FROM document_value_buzzwords WHERE field_key = 'email_newsletter'")
    )
    op.drop_column("mandants", "email_domain")
    op.drop_column("suppliers", "email_domain")
    op.drop_column("customers", "email_domain")
    op.drop_column("document_types", "allowed_entity_kinds")
