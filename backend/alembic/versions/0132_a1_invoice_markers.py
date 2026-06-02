"""A1 unambiguous required markers + Polish invoice markers.

Deactivates the bare \\ba1\\b required-gate row which caused invoices to pass
the A1 required-signal check whenever the shared classification blob contained
any 'a1' token (mail body, sibling attachments, room labels, etc.).

Inserts:
  - doc_type_required_a1: precise, invoice-impossible A1-only phrases
  - doc_type_a1: same phrases as positive score markers (high priority)
  - doc_type_subcontractor_invoice + doc_type_supplier_invoice: Polish invoice markers
    (Sprzedawca/Nabywca, NIP, KSeF, Razem, Do zapłaty, …) that were absent from DB.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0132_a1_invoice_markers"
down_revision: Union[str, Sequence[str], None] = "0131_other_documents_storage_and_taxonomy"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# ── A1 precise required markers ─────────────────────────────────────────────
# Each phrase only appears in genuine A1 social-security certificates.
# None can appear in a Polish or German commercial invoice.
_REQUIRED_A1_NEW = [
    # EU regulation references (always on A1 forms, never on invoices)
    (r"\b883/2004\b", 600, True),
    (r"\b987/2009\b", 599, True),
    # ZUS validation URL
    (r"zus\.pl/a1", 598, True),
    # Polish social-security phrases (with diacritics and without)
    (r"zabezpieczenia społecznego", 596, True),
    (r"zabezpieczenia spolecznego", 595, True),
    (r"ustawodawstwie dotycz\w+", 594, True),
    (r"koordynacja systemów zabezpieczenia społecznego", 593, True),
    (r"koordynacja systemow zabezpieczenia spolecznego", 592, True),
    (r"zakład ubezpieczeń społecznych", 591, True),
    (r"zaklad ubezpieczen spolecznych", 590, True),
    # English equivalents
    (r"coordination of social security systems", 588, True),
    (r"the validity of the a1 certificate", 587, True),
    (r"portable document a1", 586, True),
    # German equivalent
    (r"koordinierung der systeme der sozialen sicherheit", 585, True),
    (r"bescheinigung über die\b.*\brechtsvorschriften", 584, True),
    (r"bescheinigung uber die\b.*\brechtsvorschriften", 583, True),
    # Retain the existing explicit short-form phrases (already in DB, idempotent)
    ("a1-bescheinigung", 497, False),
    ("a1 bescheinigung", 496, False),
    ("formular a1", 495, False),
    ("a1-formular", 494, False),
    ("formularz a1", 493, False),
    ("zaświadczenie a1", 492, False),
    ("zaswiadczenie a1", 491, False),
    ("certificate a1", 490, False),
    ("a1 certificate", 489, False),
]

# ── A1 positive score markers (same phrases, different field_key) ─────────────
_SCORE_A1_NEW = [
    (r"\b883/2004\b", 430, True),
    (r"\b987/2009\b", 429, True),
    (r"zus\.pl/a1", 428, True),
    (r"zabezpieczenia społecznego", 427, True),
    (r"zabezpieczenia spolecznego", 426, True),
    (r"ustawodawstwie dotycz\w+", 425, True),
    (r"koordynacja systemów zabezpieczenia społecznego", 424, True),
    (r"koordynacja systemow zabezpieczenia spolecznego", 423, True),
    (r"zakład ubezpieczeń społecznych", 422, True),
    (r"zaklad ubezpieczen spolecznych", 421, True),
    (r"coordination of social security systems", 419, True),
    (r"the validity of the a1 certificate", 418, True),
    (r"portable document a1", 417, True),
    (r"koordinierung der systeme der sozialen sicherheit", 416, True),
    (r"pd\s*a1\b", 415, True),
]

# ── Polish invoice markers for subcontractor_invoice + supplier_invoice ───────
# These are invoice-document-specific terms missing from the current DB.
_POLISH_INVOICE_MARKERS = [
    # Party-block labels
    ("sprzedawca", 120, False),
    ("nabywca", 120, False),
    # Tax ID (shared with some certs but as cluster with amounts unambiguous)
    (r"\bnip\b", 115, True),
    # KSeF (Polish National e-Invoice System) — invoices only
    ("numer ksef", 150, False),
    (r"\bksef\b", 148, True),
    # Amount/total labels
    ("razem", 110, False),
    ("do zapłaty", 118, False),
    ("do zaplaty", 118, False),
    # Invoice header labels
    ("data wystawienia", 112, False),
    ("data sprzedaży", 112, False),
    ("data sprzedazy", 112, False),
    ("numer faktury", 115, False),
    (r"\bfaktura\s+\d", 130, True),
    # Polish invoice platform watermark
    (r"fakturowo\.pl", 140, True),
    # Polish PLN display
    (r"\bpln\b", 105, True),
    # Currency conversion footnote (appears on PL invoices billed in EUR)
    (r"tabela kursów.*nbp", 145, True),
    (r"tabela kursow.*nbp", 145, True),
]

_INVOICE_DOC_TYPES = ("doc_type_subcontractor_invoice", "doc_type_supplier_invoice")

_REGEX_FIELD_KEYS_REQUIRED_A1 = {
    "doc_type_required_a1",
    "doc_type_a1",
    "doc_type_subcontractor_invoice",
    "doc_type_supplier_invoice",
}


def _upsert(conn, field_key: str, pattern: str, priority: int, is_regex: bool) -> None:
    conn.execute(
        sa.text(
            """
            INSERT INTO document_value_buzzwords
                (id, field_key, locale, pattern, priority, is_regex, is_active, created_at, updated_at)
            SELECT
                gen_random_uuid(), CAST(:field_key AS varchar), 'pl', :pattern, :priority, :is_regex, true, now(), now()
            WHERE NOT EXISTS (
                SELECT 1 FROM document_value_buzzwords
                WHERE field_key = CAST(:field_key AS varchar)
                  AND lower(pattern) = lower(:pattern)
                  AND deleted_at IS NULL
            )
            """
        ),
        {"field_key": field_key, "pattern": pattern, "priority": priority, "is_regex": is_regex},
    )


def upgrade() -> None:
    conn = op.get_bind()

    # 1a) Deactivate the bare \ba1\b required-gate row (loophole).
    conn.execute(
        sa.text(
            """
            UPDATE document_value_buzzwords
               SET is_active = false, deleted_at = now()
             WHERE field_key = 'doc_type_required_a1'
               AND pattern = :pattern
               AND deleted_at IS NULL
            """
        ),
        {"pattern": r"\ba1\b"},
    )

    # 1b) Insert precise A1 required markers.
    for pattern, priority, is_regex in _REQUIRED_A1_NEW:
        _upsert(conn, "doc_type_required_a1", pattern, priority, is_regex)

    # 1c) Insert precise A1 positive score markers.
    for pattern, priority, is_regex in _SCORE_A1_NEW:
        _upsert(conn, "doc_type_a1", pattern, priority, is_regex)

    # 1d) Insert Polish invoice markers for both invoice doc types.
    for doc_type in _INVOICE_DOC_TYPES:
        for pattern, priority, is_regex in _POLISH_INVOICE_MARKERS:
            _upsert(conn, doc_type, pattern, priority, is_regex)


def downgrade() -> None:
    conn = op.get_bind()

    # Re-activate the bare \ba1\b row.
    conn.execute(
        sa.text(
            """
            UPDATE document_value_buzzwords
               SET is_active = true, deleted_at = NULL
             WHERE field_key = 'doc_type_required_a1'
               AND pattern = :pattern
            """
        ),
        {"pattern": r"\ba1\b"},
    )

    # Soft-delete rows inserted in upgrade.
    for pattern, _priority, _is_regex in _REQUIRED_A1_NEW:
        conn.execute(
            sa.text(
                "UPDATE document_value_buzzwords SET deleted_at = now() "
                "WHERE field_key = 'doc_type_required_a1' AND lower(pattern) = lower(:pattern) AND deleted_at IS NULL"
            ),
            {"pattern": pattern},
        )
    for pattern, _priority, _is_regex in _SCORE_A1_NEW:
        conn.execute(
            sa.text(
                "UPDATE document_value_buzzwords SET deleted_at = now() "
                "WHERE field_key = 'doc_type_a1' AND lower(pattern) = lower(:pattern) AND deleted_at IS NULL"
            ),
            {"pattern": pattern},
        )
    for doc_type in _INVOICE_DOC_TYPES:
        for pattern, _priority, _is_regex in _POLISH_INVOICE_MARKERS:
            conn.execute(
                sa.text(
                    "UPDATE document_value_buzzwords SET deleted_at = now() "
                    "WHERE field_key = :fk AND lower(pattern) = lower(:pattern) AND deleted_at IS NULL"
                ),
                {"fk": doc_type, "pattern": pattern},
            )
