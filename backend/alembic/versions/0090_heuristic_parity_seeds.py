"""Heuristic parity seeds placeholder (BLOCK H / HM-06).

Revision ID: 0090_heuristic_parity_seeds
Revises: 0089_email_doc_types

Seeds are applied idempotently via scripts (not inline SQL):
  - scripts/migrate_term_catalog_to_buzzwords.py --apply
  - scripts/migrate_message_fallback_to_matching_rules.py --apply
  - scripts/migrate_arbitrator_to_buzzwords.py --apply
  - scripts/migrate_bool_module_keywords.py --apply

This migration is a no-op placeholder so Alembic chain stays valid until
HM-06 checkpoint promotes script seeds into revision-managed SQL if needed.
"""
from __future__ import annotations

from typing import Sequence, Union

revision: str = "0090_heuristic_parity_seeds"
down_revision: Union[str, Sequence[str], None] = "0089_email_doc_types"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Intentional no-op: run backend/scripts/migrate_* --apply for idempotent seeds.
    pass


def downgrade() -> None:
    # Legacy hardcode remains authoritative; no automatic rollback of mirrored rows.
    pass
