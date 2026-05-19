"""Add German Rechnungs-Nr. regex to invoice_nr buzzword catalog.

Common invoice headers use „Rechnungs-Nr.“ (with genitive -s); label-only
matching missed it because ``rechnungsnr`` is not a substring of ``rechnungs-nr``.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0044_rechnungs_nr_buzzword"
down_revision: Union[str, Sequence[str], None] = "0043_documents_invoices_tax_id"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Fixed id for idempotent downgrade
_BUZZWORD_ID = "f3c8a9b1-7d2e-4c5a-9b8e-1a2b3c4d5e6f"
_PATTERN = r"\brechnungs[\s.\-]*nr\.?\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})"


def upgrade() -> None:
    # Priority 315 — slightly above baseline 300 regex rows from 0040
    op.execute(
        sa.text(
            f"""
            INSERT INTO document_value_buzzwords
                (id, field_key, locale, pattern, priority, is_regex, is_active, created_at, updated_at)
            VALUES
                ('{_BUZZWORD_ID}'::uuid, 'invoice_nr', 'de', '{_PATTERN}', 315, true, true, now(), now())
            """
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            f"DELETE FROM document_value_buzzwords WHERE id = '{_BUZZWORD_ID}'::uuid"
        )
    )
