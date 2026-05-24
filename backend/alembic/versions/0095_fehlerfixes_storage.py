"""Fehlerfixes 24.05.2026: rename documents→documents_suscheine, documents_other, doc types, gewerbe buzzwords."""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0095_fehlerfixes_storage"
down_revision: Union[str, Sequence[str], None] = "0094_other_contacts_id_default"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_DOC_TYPES = [
    ("abnahmeprotokoll", "Abnahmeprotokoll", "documents_projects", ["kunde", "kundenkontakt"]),
    ("projektdaten", "Projektdaten", "documents_projects", ["kunde", "kundenkontakt"]),
    ("bilder", "Bilder", "documents_projects", ["kunde", "kundenkontakt"]),
    ("audio_message", "Audinachricht", "documents_other", ["mandant", "mandantkontakt"]),
    ("mp3", "MP3", "documents_other", ["mandant", "mandantkontakt"]),
    ("audinachricht", "Audinachricht (E-Mail)", "documents_other", ["mandant", "mandantkontakt"]),
]

_GEWERBE_BUZZWORDS = [
    ("doc_type_trade_registration", "ceidg", 95),
    ("doc_type_trade_registration", "centralnej ewidencji", 85),
    ("doc_type_trade_registration", "gospodarcza", 75),
    ("doc_type_trade_registration", "geschäftstätigkeit", 80),
    ("doc_type_trade_registration", "geschaftstatigkeit", 80),
    ("doc_type_trade_registration", "handelsregister", 90),
    ("doc_type_trade_registration", "gewerbeanmeldung", 95),
    ("doc_type_trade_registration", "trade registration", 85),
]

_H1_BUZZWORDS = [
    ("doc_type_abnahmeprotokoll", "abnahmeprotokoll", 90),
    ("doc_type_projektdaten", "projektdaten", 90),
    ("doc_type_bilder", "bilder", 85),
    ("doc_type_audio_message", "audio", 80),
    ("doc_type_mp3", "mp3", 95),
    ("doc_type_audinachricht", "audinachricht", 90),
]


def upgrade() -> None:
    conn = op.get_bind()
    has_documents = conn.execute(
        sa.text("SELECT to_regclass('public.documents') IS NOT NULL")
    ).scalar()
    has_suscheine = conn.execute(
        sa.text("SELECT to_regclass('public.documents_suscheine') IS NOT NULL")
    ).scalar()
    if has_documents and not has_suscheine:
        op.rename_table("documents", "documents_suscheine")
    has_other = conn.execute(
        sa.text("SELECT to_regclass('public.documents_other') IS NOT NULL")
    ).scalar()
    if not has_other:
        conn.execute(sa.text("CREATE TABLE documents_other (LIKE documents_suscheine INCLUDING DEFAULTS INCLUDING CONSTRAINTS)"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_documents_other_owner ON documents_other (owner_kind, owner_id)"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_documents_other_type_expiry ON documents_other (document_type_id, valid_until)"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_documents_other_content_hash ON documents_other (content_hash)"))

    conn.execute(
        sa.text(
            """
            UPDATE document_types
            SET storage_data_table = 'documents_suscheine',
                storage_target_table = 'documents_suscheine'
            WHERE deleted_at IS NULL
              AND (storage_data_table = 'documents' OR storage_target_table = 'documents')
            """
        )
    )

    with op.get_context().autocommit_block():
        for code, *_ in _NEW_DOC_TYPES:
            conn.execute(sa.text(f"ALTER TYPE document_type_code ADD VALUE IF NOT EXISTS '{code}'"))

    for code, label_de, storage, kinds in _NEW_DOC_TYPES:
        conn.execute(
            sa.text(
                """
                INSERT INTO document_types
                    (id, code, label_de, file_format, storage_data_table, storage_target_table,
                     allowed_entity_kinds, has_expiry, is_mandatory_default, created_at, updated_at)
                SELECT gen_random_uuid(), :code, :label_de, 'PDF', :storage, :storage, :kinds,
                       false, false, now(), now()
                WHERE NOT EXISTS (
                    SELECT 1 FROM document_types WHERE code = :code AND deleted_at IS NULL
                )
                """
            ),
            {"code": code, "label_de": label_de, "storage": storage, "kinds": kinds},
        )

    for field_key, pattern, priority in _GEWERBE_BUZZWORDS + _H1_BUZZWORDS:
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


def downgrade() -> None:
    conn = op.get_bind()
    for field_key, pattern, _priority in _GEWERBE_BUZZWORDS + _H1_BUZZWORDS:
        conn.execute(
            sa.text(
                "UPDATE document_value_buzzwords SET deleted_at = now() "
                "WHERE field_key = :field_key AND lower(pattern) = lower(:pattern) AND deleted_at IS NULL"
            ),
            {"field_key": field_key, "pattern": pattern},
        )
    for code, *_ in _NEW_DOC_TYPES:
        conn.execute(
            sa.text("UPDATE document_types SET deleted_at = now() WHERE code = :code AND deleted_at IS NULL"),
            {"code": code},
        )
    conn.execute(
        sa.text(
            """
            UPDATE document_types
            SET storage_data_table = 'documents',
                storage_target_table = 'documents'
            WHERE deleted_at IS NULL
              AND storage_data_table = 'documents_suscheine'
            """
        )
    )
    has_other = conn.execute(
        sa.text("SELECT to_regclass('public.documents_other') IS NOT NULL")
    ).scalar()
    if has_other:
        op.drop_table("documents_other")
    has_suscheine = conn.execute(
        sa.text("SELECT to_regclass('public.documents_suscheine') IS NOT NULL")
    ).scalar()
    has_documents = conn.execute(
        sa.text("SELECT to_regclass('public.documents') IS NOT NULL")
    ).scalar()
    if has_suscheine and not has_documents:
        op.rename_table("documents_suscheine", "documents")
