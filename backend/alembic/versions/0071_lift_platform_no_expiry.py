"""Hebebühnenschein ohne Ablaufdatum + doc-type classification buzzwords.

Revision ID: 0071_lift_platform_no_expiry
Revises: 0070_document_ocr_cache
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0071_lift_platform_no_expiry"
down_revision: Union[str, None] = "0070_document_ocr_cache"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Compound-only doc-type buzzwords (field_key doc_type_{code}).
_DOC_TYPE_BUZZWORDS = [
    (
        "c1c2c3d4-1111-4222-8333-444455556001",
        "doc_type_a1",
        "de",
        r"\ba1[\s\-]*(bescheinigung|formular|nachweis)\b",
        400,
        True,
    ),
    (
        "c1c2c3d4-1111-4222-8333-444455556002",
        "doc_type_a1",
        "pl",
        r"\b(formularz\s+a1|zaświadczenie\s+a1|zaswiadczenie\s+a1)\b",
        395,
        True,
    ),
    (
        "c1c2c3d4-1111-4222-8333-444455556003",
        "doc_type_a1",
        "en",
        r"\bcertificate\s+a1\b|\ba1\s+certificate\b",
        390,
        True,
    ),
    (
        "c1c2c3d4-1111-4222-8333-444455556004",
        "doc_type_tax_certificate",
        "de",
        r"\b(steuerbescheinigung|steuerbescheid|steuerschuldnerschaft|freistellungsbescheinigung|bescheinigung in steuersachen)\b",
        380,
        True,
    ),
    (
        "c1c2c3d4-1111-4222-8333-444455556005",
        "doc_type_tax_certificate",
        "de",
        r"\b(umsatzsteuer-identifikationsnummer|ust-id|steuer-id)\b",
        370,
        True,
    ),
    (
        "c1c2c3d4-1111-4222-8333-444455556006",
        "doc_type_tax_certificate",
        "pl",
        r"\b(zaświadczenie podatkowe|urzad skarbowy|urząd skarbowy)\b",
        365,
        True,
    ),
    (
        "c1c2c3d4-1111-4222-8333-444455556007",
        "doc_type_lift_platform_license",
        "de",
        r"\b(hebebühne|hebebuehne|hubarbeitsbühne|hubarbeitsbuehne|arbeitsbühne|arbeitsbuehne)\b",
        360,
        True,
    ),
    (
        "c1c2c3d4-1111-4222-8333-444455556008",
        "doc_type_lift_platform_license",
        "pl",
        r"\bpodest ruchomy\b",
        355,
        True,
    ),
    (
        "c1c2c3d4-1111-4222-8333-444455556009",
        "doc_type_lift_platform_license",
        "en",
        r"\b(lift platform|aerial work platform|scissor lift)\b",
        350,
        True,
    ),
    (
        "c1c2c3d4-1111-4222-8333-444455556010",
        "doc_type_forklift_license",
        "de",
        r"\b(staplerschein|gabelstapler|flurförderfahrzeug)\b",
        340,
        True,
    ),
    (
        "c1c2c3d4-1111-4222-8333-444455556011",
        "doc_type_welder_pass",
        "de",
        r"\b(schwei[ßs]erpass|schweisserpass)\b",
        330,
        True,
    ),
    (
        "c1c2c3d4-1111-4222-8333-444455556012",
        "doc_type_insurance",
        "de",
        r"\b(versicherungsbestätigung|haftpflichtversicherung)\b",
        320,
        True,
    ),
]


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            UPDATE document_types
            SET has_expiry = false, updated_at = now()
            WHERE code = 'lift_platform_license'
            """
        )
    )
    conn.execute(
        sa.text(
            """
            UPDATE documents d
            SET valid_until = NULL, updated_at = now()
            FROM document_types dt
            WHERE d.document_type_id = dt.id
              AND dt.code = 'lift_platform_license'
              AND d.deleted_at IS NULL
            """
        )
    )
    for row_id, field_key, lang, pattern, priority, is_regex in _DOC_TYPE_BUZZWORDS:
        exists = conn.execute(
            sa.text("SELECT 1 FROM document_value_buzzwords WHERE id = CAST(:id AS uuid)"),
            {"id": row_id},
        ).scalar()
        if exists:
            continue
        conn.execute(
            sa.text(
                """
                INSERT INTO document_value_buzzwords
                    (id, field_key, locale, pattern, priority, is_active, is_regex, created_at, updated_at)
                VALUES
                    (CAST(:id AS uuid), :field_key, :lang, :pattern, :priority, true, :is_regex, now(), now())
                """
            ),
            {
                "id": row_id,
                "field_key": field_key,
                "lang": lang,
                "pattern": pattern,
                "priority": priority,
                "is_regex": is_regex,
            },
        )


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            UPDATE document_types
            SET has_expiry = true, updated_at = now()
            WHERE code = 'lift_platform_license'
            """
        )
    )
    for row_id, *_ in _DOC_TYPE_BUZZWORDS:
        conn.execute(
            sa.text("DELETE FROM document_value_buzzwords WHERE id = CAST(:id AS uuid)"),
            {"id": row_id},
        )
