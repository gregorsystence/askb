"""Background CRM note enrichment helpers."""
from __future__ import annotations

import logging
import threading
from uuid import UUID

from app.core.db import SessionLocal
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.services.entity_crm_research import enrich_customer_contact_notes, enrich_customer_notes

logger = logging.getLogger(__name__)


def _run_customer_enrichment(customer_id: UUID) -> None:
    db = SessionLocal()
    try:
        row = db.get(Customer, customer_id)
        if not row or row.deleted_at is not None:
            return
        row.notes = enrich_customer_notes(
            row.notes,
            company_name=row.company_name,
            email=row.customer_email,
            city=row.city,
            country=row.country,
        )
        db.commit()
    except Exception as exc:
        logger.warning("customer_crm_enrichment_failed id=%s err=%s", customer_id, exc)
        db.rollback()
    finally:
        db.close()


def _run_customer_contact_enrichment(contact_id: UUID) -> None:
    db = SessionLocal()
    try:
        contact = db.get(CustomerContact, contact_id)
        if not contact or contact.deleted_at is not None or not contact.customer_id:
            return
        customer = db.get(Customer, contact.customer_id)
        if not customer or customer.deleted_at is not None:
            return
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
        db.commit()
    except Exception as exc:
        logger.warning("customer_contact_crm_enrichment_failed id=%s err=%s", contact_id, exc)
        db.rollback()
    finally:
        db.close()


def schedule_customer_crm_enrichment(customer_id: UUID) -> None:
    threading.Thread(target=_run_customer_enrichment, args=(customer_id,), daemon=True).start()


def schedule_customer_contact_crm_enrichment(contact_id: UUID) -> None:
    threading.Thread(target=_run_customer_contact_enrichment, args=(contact_id,), daemon=True).start()


__all__ = ["schedule_customer_contact_crm_enrichment", "schedule_customer_crm_enrichment"]
