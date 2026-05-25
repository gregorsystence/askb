"""Add contract_until and contract_name to documents_contracts."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0097_contract_until_name"
down_revision = "0096_integrity_scan"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("documents_contracts", sa.Column("contract_until", sa.Date(), nullable=True))
    op.add_column("documents_contracts", sa.Column("contract_name", sa.String(length=255), nullable=True))
    op.execute(
        """
        UPDATE document_types
        SET allowed_entity_kinds = ARRAY['lieferant', 'kunde', 'mandant', 'subunternehmer']::varchar[]
        WHERE code = 'contract'
          AND NOT ('subunternehmer' = ANY(COALESCE(allowed_entity_kinds, ARRAY[]::varchar[])))
        """
    )


def downgrade() -> None:
    op.drop_column("documents_contracts", "contract_name")
    op.drop_column("documents_contracts", "contract_until")
