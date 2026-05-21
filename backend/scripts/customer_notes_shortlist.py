"""Append Exentec web-research shortlist to customer notes."""
from __future__ import annotations

import re
import sys
from pathlib import Path

from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal  # noqa: E402
from app.models.customer import Customer  # noqa: E402
from app.services.customer_notes_format import append_customer_notes_html  # noqa: E402


def normalize_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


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

        shortlist_html = (
            '<p><strong>Website:</strong> <a href="https://www.exentec.net/">https://www.exentec.net/</a></p>'
            "<p><strong>Parent/Group context:</strong> Exyte Technology &amp; Services brand (launched 2020)</p>"
            "<p><strong>HQ address hint:</strong> Rosine Starz Str. 2-4, 71272 Renningen, Germany</p>"
            "<p><strong>Positioning:</strong> mission-critical cleanroom and high-tech process technology</p>"
            "<p><strong>Industries:</strong> semiconductor, PV/battery, life sciences</p>"
            "<p><strong>Production footprint (public claims):</strong> Germany + Czech Republic sites</p>"
        )
        row.notes = append_customer_notes_html(row.notes, shortlist_html)
        db.commit()
        print(f"Customer shortlist updated: {row.id} ({row.company_name})")
    finally:
        db.close()


if __name__ == "__main__":
    main()
