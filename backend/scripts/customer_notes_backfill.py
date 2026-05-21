#!/usr/bin/env python3
"""Backfill customer/contact notes: remove technical mail-stage traces and add CRM checklists."""
from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import or_, select

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal  # noqa: E402
from app.models.customer import Customer  # noqa: E402
from app.models.customer_contact import CustomerContact  # noqa: E402
from app.services.entity_crm_research import (  # noqa: E402
    enrich_customer_contact_notes,
    enrich_customer_notes,
    is_technical_notes,
)


def main() -> None:
    db = SessionLocal()
    updated_customers = 0
    updated_contacts = 0
    try:
        customers = db.execute(
            select(Customer).where(
                Customer.deleted_at.is_(None),
                or_(
                    Customer.notes.ilike("%source=mail_stage%"),
                    Customer.notes.ilike("%mail_stage_item=%"),
                    Customer.notes.ilike("%row=%"),
                ),
            )
        ).scalars().all()
        for row in customers:
            if not is_technical_notes(row.notes):
                continue
            row.notes = enrich_customer_notes(
                row.notes,
                company_name=row.company_name,
                email=row.customer_email,
                city=row.city,
                country=row.country,
            )
            updated_customers += 1

        contacts = db.execute(
            select(CustomerContact, Customer)
            .join(Customer, CustomerContact.customer_id == Customer.id)
            .where(
                CustomerContact.deleted_at.is_(None),
                Customer.deleted_at.is_(None),
                or_(
                    CustomerContact.notes.ilike("%source=mail_stage%"),
                    CustomerContact.notes.ilike("%mail_stage_item=%"),
                    CustomerContact.notes.ilike("%row=%"),
                ),
            )
        ).all()
        for contact, customer in contacts:
            if not is_technical_notes(contact.notes):
                continue
            contact_name = " ".join(x for x in [contact.first_name, contact.last_name] if x).strip()
            contact.notes = enrich_customer_contact_notes(
                contact.notes,
                company_name=customer.company_name,
                contact_name=contact_name or contact.last_name,
                email=contact.email,
                position=contact.position,
                city=customer.city,
                country=customer.country,
            )
            updated_contacts += 1

        db.commit()
        print(f"updated_customers={updated_customers} updated_contacts={updated_contacts}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
