"""Recompute contractor_name_normalized with NFKD + Polish-folding logic.

Revision ID: 0011_contractor_normalize
Revises: 0010_documents_variante_b
Create Date: 2026-05-14
"""
from __future__ import annotations

import re
import unicodedata
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0011_contractor_normalize"
down_revision: Union[str, Sequence[str], None] = "0010_documents_variante_b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_PL_MAP = str.maketrans({
    "\u0105": "a", "\u0107": "c", "\u0119": "e", "\u0142": "l", "\u0144": "n",
    "\u00f3": "o", "\u015b": "s", "\u017a": "z", "\u017c": "z",
    "\u0104": "A", "\u0106": "C", "\u0118": "E", "\u0141": "L", "\u0143": "N",
    "\u00d3": "O", "\u015a": "S", "\u0179": "Z", "\u017b": "Z",
})


def _ascii_fold(value: str) -> str:
    s = (value or "").translate(_PL_MAP)
    s = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def _normalize(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", _ascii_fold(value).strip().lower())
    return cleaned.strip("_")


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, contractor_name, contractor_first_name "
            "FROM contractors"
        )
    ).fetchall()
    used: set[str] = set()
    for row in rows:
        last = row.contractor_name or ""
        first = row.contractor_first_name or ""
        combined = f"{last} {first}".strip()
        base = _normalize(combined) or _normalize(last) or "unknown"
        candidate = base
        counter = 0
        while candidate in used:
            counter += 1
            candidate = f"{base}_{counter}"
        used.add(candidate)
        bind.execute(
            sa.text(
                "UPDATE contractors SET contractor_name_normalized = :norm "
                "WHERE id = :id"
            ),
            {"norm": candidate, "id": row.id},
        )


def downgrade() -> None:
    # No-op: previous values are not preserved.
    pass
