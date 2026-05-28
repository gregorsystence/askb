"""0111 — payment_posting_accounts reference table + top-match seeds."""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0111_payment_posting_accounts"
down_revision: Union[str, Sequence[str], None] = "0110_payment_bb_external_unique"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SEEDS: tuple[tuple[str, str, str, str, bool, int, list[str] | None], ...] = (
    (
        "1800",
        "Privatentnahmen allgemein",
        "Ausgang an Inhaber / Privatentnahme im Verwendungszweck",
        "outgoing",
        True,
        300,
        None,
    ),
    (
        "3123",
        "Sonstige Leistungen §13b 19% VSt/USt",
        "Subunternehmer-Rechnung (RG-NR) — EU-Dienstleistung",
        "outgoing",
        True,
        300,
        ["subunternehmer"],
    ),
    (
        "4673",
        "Reisekosten Unternehmer Fahrtkosten",
        "Taxi/Bahn/Flug — Reisekosten Unternehmer",
        "outgoing",
        False,
        120,
        None,
    ),
    (
        "4810",
        "Reparaturen/Instandhaltung",
        "Handwerker/Wartung — betriebliche Aufwendungen",
        "outgoing",
        False,
        110,
        None,
    ),
    (
        "8400",
        "Erlöse 19% USt",
        "Eingang von Kunden — Umsatzerlöse",
        "incoming",
        True,
        280,
        ["kunde"],
    ),
)


def upgrade() -> None:
    op.create_table(
        "payment_posting_accounts",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("account_number", sa.String(length=16), nullable=False),
        sa.Column("label_de", sa.String(length=255), nullable=False),
        sa.Column("description_de", sa.Text(), nullable=True),
        sa.Column("direction", sa.String(length=16), nullable=False, server_default="both"),
        sa.Column("entity_kinds", JSONB(), nullable=True),
        sa.Column("is_top_match", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_payment_posting_accounts_number_active",
        "payment_posting_accounts",
        ["account_number"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    conn = op.get_bind()
    for account_number, label_de, description_de, direction, is_top_match, priority, entity_kinds in _SEEDS:
        kinds_json = json.dumps(entity_kinds) if entity_kinds else None
        if kinds_json is None:
            conn.execute(
                sa.text(
                    """
                    INSERT INTO payment_posting_accounts
                        (account_number, label_de, description_de, direction, entity_kinds,
                         is_top_match, priority, is_active, created_at, updated_at)
                    SELECT :account_number, :label_de, :description_de, :direction, NULL,
                           :is_top_match, :priority, true, now(), now()
                    WHERE NOT EXISTS (
                        SELECT 1 FROM payment_posting_accounts
                        WHERE account_number = CAST(:account_number AS varchar) AND deleted_at IS NULL
                    )
                    """
                ),
                {
                    "account_number": account_number,
                    "label_de": label_de,
                    "description_de": description_de,
                    "direction": direction,
                    "is_top_match": is_top_match,
                    "priority": priority,
                },
            )
        else:
            conn.execute(
                sa.text(
                    """
                    INSERT INTO payment_posting_accounts
                        (account_number, label_de, description_de, direction, entity_kinds,
                         is_top_match, priority, is_active, created_at, updated_at)
                    SELECT :account_number, :label_de, :description_de, :direction,
                           CAST(:entity_kinds AS jsonb),
                           :is_top_match, :priority, true, now(), now()
                    WHERE NOT EXISTS (
                        SELECT 1 FROM payment_posting_accounts
                        WHERE account_number = CAST(:account_number AS varchar) AND deleted_at IS NULL
                    )
                    """
                ),
                {
                    "account_number": account_number,
                    "label_de": label_de,
                    "description_de": description_de,
                    "direction": direction,
                    "entity_kinds": kinds_json,
                    "is_top_match": is_top_match,
                    "priority": priority,
                },
            )


def downgrade() -> None:
    op.drop_index("ix_payment_posting_accounts_number_active", table_name="payment_posting_accounts")
    op.drop_table("payment_posting_accounts")
