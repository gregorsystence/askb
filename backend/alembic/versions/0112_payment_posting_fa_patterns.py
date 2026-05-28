"""0112 — purpose_patterns on payment_posting_accounts + Finanzamt seeds."""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0112_payment_posting_fa_patterns"
down_revision: Union[str, Sequence[str], None] = "0111_payment_posting_accounts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_FA_SEEDS: tuple[tuple[str, str, str, str, bool, int, list[str] | None, list[dict]], ...] = (
    (
        "1780",
        "Umsatzsteuer Finanzamt",
        "USt-Vorauszahlung / Umsatzsteuer an Finanzamt",
        "outgoing",
        True,
        290,
        ["finanzamt"],
        [
            {"field": "purpose", "pattern": r"umsatzsteuer|u\.?\s*st\.?|mwst|mehrwertsteuer|ust-?va|voranmeldung", "weight": 92},
            {"field": "counterparty", "pattern": r"finanzamt|landesamt|kasse|steuerkasse", "weight": 70},
        ],
    ),
    (
        "1810",
        "Einkommensteuer Finanzamt",
        "ESt / Lohnsteueranmeldung an Finanzamt",
        "outgoing",
        True,
        285,
        ["finanzamt"],
        [
            {"field": "purpose", "pattern": r"einkommensteuer|e\.?\s*st\.?|lohnsteuer|eink\.-?steuer|est-voraus", "weight": 92},
            {"field": "counterparty", "pattern": r"finanzamt|landesamt|kasse|steuerkasse", "weight": 70},
        ],
    ),
    (
        "1571",
        "FA Erstattung USt",
        "Erstattung / Guthaben vom Finanzamt (USt)",
        "incoming",
        True,
        275,
        ["finanzamt"],
        [
            {"field": "purpose", "pattern": r"erstattung|rückerstattung|guthaben|tax\s+refund|auszahlung.*ust|vorsteuer.*erstatt", "weight": 90},
            {"field": "counterparty", "pattern": r"finanzamt|landesamt|kasse|steuerkasse", "weight": 75},
        ],
    ),
    (
        "1770",
        "Sonstige Steuern FA",
        "Gewerbesteuer / Kirchensteuer / sonstige FA-Zahlungen",
        "outgoing",
        False,
        200,
        ["finanzamt"],
        [
            {"field": "purpose", "pattern": r"gewerbesteuer|kirchensteuer|solidaritätszuschlag|solz|steuer\b", "weight": 75},
            {"field": "counterparty", "pattern": r"finanzamt|landesamt|kasse|steuerkasse", "weight": 65},
        ],
    ),
)


def upgrade() -> None:
    op.add_column(
        "payment_posting_accounts",
        sa.Column("purpose_patterns", JSONB(), nullable=True),
    )

    conn = op.get_bind()

    # Subunternehmer 3123: entity match reicht (ohne RG-NR-Pflicht)
    conn.execute(
        sa.text(
            """
            UPDATE payment_posting_accounts
            SET description_de = 'Subunternehmer-Ausgang — §13b Leistungen',
                updated_at = now()
            WHERE account_number = '3123' AND deleted_at IS NULL
            """
        )
    )

    for account_number, label_de, description_de, direction, is_top_match, priority, entity_kinds, patterns in _FA_SEEDS:
        kinds_json = json.dumps(entity_kinds) if entity_kinds else None
        patterns_json = json.dumps(patterns)
        conn.execute(
            sa.text(
                """
                INSERT INTO payment_posting_accounts
                    (account_number, label_de, description_de, direction, entity_kinds,
                     purpose_patterns, is_top_match, priority, is_active, created_at, updated_at)
                SELECT :account_number, :label_de, :description_de, :direction,
                       CAST(:entity_kinds AS jsonb),
                       CAST(:purpose_patterns AS jsonb),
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
                "purpose_patterns": patterns_json,
                "is_top_match": is_top_match,
                "priority": priority,
            },
        )


def downgrade() -> None:
    conn = op.get_bind()
    for account_number, *_ in _FA_SEEDS:
        conn.execute(
            sa.text(
                """
                UPDATE payment_posting_accounts
                SET deleted_at = now(), updated_at = now()
                WHERE account_number = :account_number AND deleted_at IS NULL
                """
            ),
            {"account_number": account_number},
        )
    op.drop_column("payment_posting_accounts", "purpose_patterns")
