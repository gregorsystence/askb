"""Enrich supplier master data for Anthez Fotografie."""
from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal  # noqa: E402
from app.models.supplier import Supplier  # noqa: E402


def append_audit_note(existing: str | None, addition: str) -> str:
    base = (existing or "").strip()
    if not base:
        return addition
    return f"{base}\n\n{addition}"


def main() -> None:
    db = SessionLocal()
    try:
        row = db.execute(
            select(Supplier)
            .where(Supplier.deleted_at.is_(None), Supplier.name.ilike("%anthez%"))
            .order_by(Supplier.updated_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if row is None:
            print("No supplier with name like 'anthez' found.")
            return

        row.name = "AntheZ Fotografie"
        row.first_name = "Gregor"
        row.email = "ga@anthez.de"
        row.phone = "+49 30 47 37 40 05"
        row.street = "Weinmeisterstraße"
        row.house_number = "9a"
        row.postal_code = "10178"
        row.city = "Berlin"
        row.country = "Deutschland"
        row.category = row.category or "Fotografie"
        row.status = "active"

        ts = datetime.now(UTC).isoformat()
        audit = (
            f"[{ts}] source=referenced_plus_web\n"
            "- Impressum: https://www.anthez-fotografie.de/impressum/\n"
            "- Kontakt: https://www.anthez-fotografie.de/kontakt/\n"
            "- Filled structured supplier fields for AntheZ Fotografie."
        )
        row.notes = append_audit_note(row.notes, audit)
        db.commit()
        print(f"Updated supplier {row.id} -> {row.name}")
    finally:
        db.close()


if __name__ == "__main__":
    main()

