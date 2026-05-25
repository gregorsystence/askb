"""Rahmenvertrag SU buzzwords in document_value_buzzwords (H1 + H2)."""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0098_contract_rahmenvertrag_buzzwords"
down_revision: Union[str, Sequence[str], None] = "0097_contract_until_name"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# H1 — Doc-Type-Klassifizierung (doc_type_*)
_H1_CONTRACT = [
    ("doc_type_contract", "rahmenvertrag für subunternehmer", 110),
    ("doc_type_contract", "rahmenvertrag fur subunternehmer", 109),
    ("doc_type_contract", "rahmenvertrag subunternehmer", 108),
    ("doc_type_contract", "askb anlagenservice", 105),
    ("doc_type_contract", "rahmenvertrag zwischen", 104),
]

_H1_REQUIRED_CONTRACT = [
    ("doc_type_required_contract", "rahmenvertrag für subunternehmer", 510),
    ("doc_type_required_contract", "rahmenvertrag fur subunternehmer", 509),
    ("doc_type_required_contract", "askb anlagenservice", 508),
    ("doc_type_required_contract", "rahmenvertragslaufzeit", 507),
    ("doc_type_required_contract", "nachfolgend auftraggeber", 506),
    ("doc_type_required_contract", "nachfolgend auftragnehmer", 505),
    ("doc_type_required_contract", "rahmenvertrag zwischen", 504),
]

# H2 — Feldextraktion contract_bool (field_key ohne doc_type_ prefix)
_H2_CONTRACT_FIELDS = [
    # contract_rahmenvertrag_su — SU-Rahmenvertrag-Erkennung
    ("contract_rahmenvertrag_su", "rahmenvertrag für subunternehmer", 100),
    ("contract_rahmenvertrag_su", "rahmenvertrag fur subunternehmer", 99),
    ("contract_rahmenvertrag_su", "rahmenvertrag subunternehmer", 98),
    ("contract_rahmenvertrag_su", "askb anlagenservice", 95),
    ("contract_rahmenvertrag_su", "rahmenvertrag zwischen", 94),
    ("contract_rahmenvertrag_su", "nachfolgend auftraggeber", 93),
    ("contract_rahmenvertrag_su", "nachfolgend auftragnehmer", 92),
    # contract_until — Laufzeit-Labels
    ("contract_until", "rahmenvertragslaufzeit", 100),
    ("contract_until", "laufzeit bis", 90),
    ("contract_until", "gültig bis", 85),
    ("contract_until", "gueltig bis", 85),
    # contract_number — Nummer-Labels (Regex ergänzt in contract_bool)
    ("contract_number", "vertragsnummer", 100),
    ("contract_number", "vertrags-nr", 95),
    ("contract_number", "vertrags nr", 94),
    # contract_party_ag / contract_party_an — Partei-Blöcke
    ("contract_party_ag", "nachfolgend auftraggeber", 100),
    ("contract_party_ag", "auftraggeber (ag)", 95),
    ("contract_party_ag", "auftraggeber (ag) genannt", 94),
    ("contract_party_an", "nachfolgend auftragnehmer", 100),
    ("contract_party_an", "auftragnehmer (an)", 95),
    ("contract_party_an", "auftragnehmer (an) genannt", 94),
    ("contract_party_block", "rahmenvertrag zwischen", 100),
    # contract_mandant — Mandant im Vertragstext
    ("contract_mandant", "askb anlagenservice", 100),
    ("contract_mandant", "askb – anlagenservice", 99),
    ("contract_mandant", "askb - anlagenservice", 98),
    # contract_signature_only — Edgecase nur Unterschriftsseite
    ("contract_signature_only", "datum", 80),
    ("contract_signature_only", "ort", 80),
    ("contract_signature_only", "unterschrift", 85),
    ("contract_signature_only", "unterzeichnet", 85),
]

_ALL_BUZZWORDS = _H1_CONTRACT + _H1_REQUIRED_CONTRACT + _H2_CONTRACT_FIELDS


def _insert_buzzwords(conn) -> None:
    for field_key, pattern, priority in _ALL_BUZZWORDS:
        conn.execute(
            sa.text(
                """
                INSERT INTO document_value_buzzwords
                    (id, field_key, locale, pattern, priority, is_regex, is_active, created_at, updated_at)
                SELECT gen_random_uuid(), CAST(:field_key AS varchar), 'de', :pattern, :priority, false, true, now(), now()
                WHERE NOT EXISTS (
                    SELECT 1 FROM document_value_buzzwords
                    WHERE field_key = CAST(:field_key AS varchar)
                      AND lower(pattern) = lower(:pattern)
                      AND deleted_at IS NULL
                )
                """
            ),
            {"field_key": field_key, "pattern": pattern, "priority": priority},
        )


def upgrade() -> None:
    _insert_buzzwords(op.get_bind())


def downgrade() -> None:
    conn = op.get_bind()
    for field_key, pattern, _priority in _ALL_BUZZWORDS:
        conn.execute(
            sa.text(
                "UPDATE document_value_buzzwords SET deleted_at = now() "
                "WHERE field_key = :field_key AND lower(pattern) = lower(:pattern) AND deleted_at IS NULL"
            ),
            {"field_key": field_key, "pattern": pattern},
        )
