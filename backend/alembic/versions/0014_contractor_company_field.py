"""Compatibility placeholder for missing historical revision.

Revision ID: 0014_contractor_company_field
Revises: 0013_doc_sharepoint_item
Create Date: 2026-05-14
"""
from __future__ import annotations

from typing import Sequence, Union


revision: str = "0014_contractor_company_field"
down_revision: Union[str, Sequence[str], None] = "0013_doc_sharepoint_item"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Historical revision file was missing in this workspace.
    # Keep as no-op to preserve upgrade path for existing databases.
    return


def downgrade() -> None:
    return
