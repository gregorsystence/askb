#!/usr/bin/env python3
"""Seed Microsoft supplier email domain match patterns."""
from __future__ import annotations

import sys
import uuid
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.entity_email_match_pattern import EntityEmailMatchPattern
from app.models.supplier import Supplier

MICROSOFT_SUPPLIER_ID = uuid.UUID("cc382895-887c-4886-89c0-f08fc7b6d539")

MICROSOFT_PATTERNS: list[tuple[str, int]] = [
    ("microsoft.com", 10),
    ("microsoft.de", 11),
    ("office.com", 20),
    ("office365.com", 21),
    ("microsoftonline.com", 22),
    ("sharepoint.com", 30),
    ("sharepointonline.com", 31),
    ("teams.mail.microsoft", 32),
    ("mail.support.microsoft.com", 33),
    ("onmicrosoft.com", 40),
    ("o365mail.microsoft.com", 41),
    ("notifications.microsoft.com", 42),
    ("communication.microsoft.com", 43),
]


def main() -> None:
    db = SessionLocal()
    try:
        supplier = db.get(Supplier, MICROSOFT_SUPPLIER_ID)
        if supplier is None:
            raise RuntimeError(f"Microsoft supplier not found: {MICROSOFT_SUPPLIER_ID}")

        existing = {
            str(row.pattern).strip().lower(): row
            for row in db.execute(
                select(EntityEmailMatchPattern).where(
                    EntityEmailMatchPattern.entity_kind == "lieferant",
                    EntityEmailMatchPattern.entity_id == MICROSOFT_SUPPLIER_ID,
                    EntityEmailMatchPattern.deleted_at.is_(None),
                )
            ).scalars().all()
        }

        created = 0
        updated = 0
        for pattern, priority in MICROSOFT_PATTERNS:
            row = existing.get(pattern)
            if row is None:
                db.add(
                    EntityEmailMatchPattern(
                        entity_kind="lieferant",
                        entity_id=MICROSOFT_SUPPLIER_ID,
                        pattern=pattern,
                        match_mode="domain_suffix",
                        priority=priority,
                        reason_code="identity_pattern_microsoft",
                        active=True,
                        notes="Microsoft corporate sender domains",
                    )
                )
                created += 1
            else:
                row.priority = priority
                row.active = True
                row.match_mode = "domain_suffix"
                row.reason_code = "identity_pattern_microsoft"
                updated += 1

        if supplier.email_domain != "microsoft.com":
            supplier.email_domain = "microsoft.com"

        db.commit()
        print(f"seed_microsoft_email_patterns_ok created={created} updated={updated} supplier={supplier.name}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
