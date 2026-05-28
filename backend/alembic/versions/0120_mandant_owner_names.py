"""0120 — Mandant Inhaber Vorname/Nachname (Einzelunternehmer)."""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0120_mandant_owner_names"
down_revision: Union[str, Sequence[str], None] = "0119_payment_posting_microsoft_o365"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("mandants", sa.Column("owner_first_name", sa.String(length=255), nullable=True))
    op.add_column("mandants", sa.Column("owner_last_name", sa.String(length=255), nullable=True))
    op.execute(
        """
        UPDATE mandants
        SET owner_first_name = 'Kai',
            owner_last_name = 'Bischoff'
        WHERE deleted_at IS NULL
          AND company_name_normalized = 'askb_anlagenservice'
          AND owner_last_name IS NULL
        """
    )


def downgrade() -> None:
    op.drop_column("mandants", "owner_last_name")
    op.drop_column("mandants", "owner_first_name")
