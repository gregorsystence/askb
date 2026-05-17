"""Append Exentec web-research shortlist to customer notes."""
from __future__ import annotations

import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal  # noqa: E402
from app.models.customer import Customer  # noqa: E402


def normalize_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


def append_note(existing: str | None, addition: str) -> str:
    existing_clean = (existing or "").strip()
    return f"{existing_clean}\n\n{addition}".strip()


def main() -> None:
    db = SessionLocal()
    try:
        row = db.execute(
            select(Customer)
            .where(Customer.deleted_at.is_(None), Customer.company_name.ilike("%exentec%"))
            .order_by(Customer.updated_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if row is None:
            row = Customer(
                company_name="Exentec",
                company_name_normalized=normalize_name("Exentec"),
                street="Rosine Starz Str.",
                house_number="2-4",
                postal_code="71272",
                city="Renningen",
                country="Deutschland",
                status="active",
            )
            db.add(row)
            db.flush()

        ts = datetime.now(UTC).isoformat()
        shortlist = (
            f"[{ts}] source=web_research_shortlist\n"
            "- Website: https://www.exentec.net/\n"
            "- Parent/Group context: Exyte Technology & Services brand (launched 2020)\n"
            "- HQ address hint: Rosine Starz Str. 2-4, 71272 Renningen, Germany\n"
            "- Positioning: mission-critical cleanroom and high-tech process technology\n"
            "- Industries: semiconductor, PV/battery, life sciences\n"
            "- Production footprint (public claims): Germany + Czech Republic sites"
        )
        row.notes = append_note(row.notes, shortlist)
        db.commit()
        print(f"Customer shortlist updated: {row.id} ({row.company_name})")
    finally:
        db.close()


if __name__ == "__main__":
    main()

