"""0135 — Align stundenzettel allowed_entity_kinds to subcontractor_timesheet pattern.

stundenzettel (on-site handwritten/Kinetics/ASKB/IFT timesheets) is now the
default subunternehmer timesheet type.  Narrow its allowed_entity_kinds from the
broad 0133 seed to match subcontractor_timesheet: subunternehmer + kunde/mandant
context so it appears in all relevant entity dropdowns.

No enum or schema change — purely a data update.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0135_stundenzettel_entity_kinds"
down_revision: Union[str, Sequence[str], None] = "0134_purchase_order_incoming_buzzwords"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ENTITY_KINDS = [
    "subunternehmer",
    "subunternehmerkontakt",
    "mandant",
    "mandantenkontakt",
    "kunde",
    "kundenkontakt",
]


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            UPDATE document_types
               SET allowed_entity_kinds = :kinds,
                   updated_at = now()
             WHERE code::text = 'stundenzettel'
               AND deleted_at IS NULL
            """
        ),
        {"kinds": _ENTITY_KINDS},
    )


def downgrade() -> None:
    # Restore the broad list from migration 0133.
    conn = op.get_bind()
    _broad = [
        "subunternehmer", "subunternehmerkontakt",
        "kunde", "kundenkontakt",
        "mandant", "mandantenkontakt",
        "lieferant", "lieferantenkontakt",
    ]
    conn.execute(
        sa.text(
            """
            UPDATE document_types
               SET allowed_entity_kinds = :kinds,
                   updated_at = now()
             WHERE code::text = 'stundenzettel'
               AND deleted_at IS NULL
            """
        ),
        {"kinds": _broad},
    )
