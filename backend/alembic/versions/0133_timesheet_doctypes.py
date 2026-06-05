"""0133 — Add internal_timesheet + stundenzettel document type codes.

Additive:
* Registers ``internal_timesheet`` (Stundenabrechnung intern, XLSX from office)
  and ``stundenzettel`` (handwritten on-site daily sheets) as new
  ``document_type_code`` enum values.
* Inserts corresponding rows in ``document_types`` (storage → documents_timesheets,
  broad allowed_entity_kinds so they appear in all entity dropdowns).

No schema columns changed.  Purely enum + seed-data additive.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0133_timesheet_doctypes"
down_revision: Union[str, Sequence[str], None] = "0132_a1_invoice_markers"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_TYPES = [
    ("internal_timesheet", "Stundenabrechnung intern"),
    ("stundenzettel", "Stundenzettel"),
]

_ALLOWED_KINDS = [
    "subunternehmer",
    "subunternehmerkontakt",
    "kunde",
    "kundenkontakt",
    "mandant",
    "mandantenkontakt",
    "lieferant",
    "lieferantenkontakt",
]


def upgrade() -> None:
    conn = op.get_bind()

    # ALTER TYPE ADD VALUE must run outside a transaction.
    with op.get_context().autocommit_block():
        for code, _ in _NEW_TYPES:
            conn.execute(sa.text(f"ALTER TYPE document_type_code ADD VALUE IF NOT EXISTS '{code}'"))

    for code, label_de in _NEW_TYPES:
        # Use f-string for the enum literal (controlled hardcoded value, not user input).
        conn.execute(
            sa.text(
                f"""
                INSERT INTO document_types
                    (id, code, label_de, file_format, storage_data_table, storage_target_table,
                     allowed_entity_kinds, has_expiry, is_mandatory_default, created_at, updated_at)
                SELECT gen_random_uuid(), '{code}'::document_type_code, :label_de,
                       'PDF', 'documents_timesheets', 'documents_timesheets',
                       :kinds, false, false, now(), now()
                WHERE NOT EXISTS (
                    SELECT 1 FROM document_types WHERE code::text = '{code}' AND deleted_at IS NULL
                )
                """
            ),
            {"label_de": label_de, "kinds": _ALLOWED_KINDS},
        )


def downgrade() -> None:
    conn = op.get_bind()
    for code, _ in _NEW_TYPES:
        conn.execute(
            sa.text(f"UPDATE document_types SET deleted_at = now() WHERE code::text = '{code}' AND deleted_at IS NULL"),
        )
