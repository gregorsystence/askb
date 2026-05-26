#!/usr/bin/env python3
"""Smoke: finanzamt + finanzamt_contacts participate in P1 UNION identity lookup."""
from __future__ import annotations

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.finanzen import Finanzamt, FinanzamtContact
from app.models.mandant import Mandant
from app.services.matchers.email_bool import apply_identity_first_resolution
from app.services.matchers.identity_email_lookup import (
    _EMAIL_UNION_SQL,
    lookup_email_hits,
    lookup_identity_candidates_by_email,
)


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise SystemExit(f"FAIL: {msg}")


def main() -> None:
    union_sql = str(_EMAIL_UNION_SQL.text or "")
    _assert("finanzamt_contacts" in union_sql, "P1 UNION SQL must include finanzamt_contacts")
    _assert("FROM finanzamt" in union_sql, "P1 UNION SQL must include finanzamt")

    engine = create_engine(Settings().database_url)
    contact_email = f"finanzamt-contact-{uuid.uuid4().hex[:10]}@example.test"
    office_email = f"finanzamt-office-{uuid.uuid4().hex[:10]}@example.test"

    with Session(engine) as db:
        mandant = db.scalars(select(Mandant).where(Mandant.deleted_at.is_(None)).limit(1)).first()
        _assert(mandant is not None, "need at least one mandant for finanzamt smoke")

        office = Finanzamt(
            mandant_id=mandant.id,
            name="Finanzamt Smoke Test",
            name_normalized="finanzamt_smoke_test",
            email=office_email,
        )
        db.add(office)
        db.flush()

        contact = FinanzamtContact(
            finanzamt_id=office.id,
            first_name="Steuer",
            last_name="Prüfer",
            email=contact_email,
        )
        db.add(contact)
        db.flush()

        office_hits = lookup_email_hits(db, office_email)
        _assert(any(h.get("source_table") == "finanzamt" for h in office_hits), office_hits)

        contact_hits = lookup_email_hits(db, contact_email)
        _assert(any(h.get("source_table") == "finanzamt_contacts" for h in contact_hits), contact_hits)

        office_candidates = lookup_identity_candidates_by_email(db, office_email)
        office_match = next((c for c in office_candidates if c.get("kind") == "finanzamt"), None)
        _assert(office_match is not None, office_candidates)
        _assert(str(office_match.get("entity_id") or "") == str(office.id), office_match)
        _assert(str(office_match.get("parent_entity_kind") or "") == "mandant", office_match)
        _assert(str(office_match.get("parent_entity_id") or "") == str(mandant.id), office_match)

        contact_candidates = lookup_identity_candidates_by_email(db, contact_email)
        finanzamt_contact = next((c for c in contact_candidates if c.get("kind") == "finanzamtkontakt"), None)
        _assert(finanzamt_contact is not None, contact_candidates)
        _assert(str(finanzamt_contact.get("parent_entity_kind") or "") == "mandant", finanzamt_contact)
        _assert(str(finanzamt_contact.get("parent_entity_id") or "") == str(mandant.id), finanzamt_contact)

        from app.models.mail_stage import MailStageItem

        item = MailStageItem(
            mailbox="smoke@askb.eu",
            message_id=f"finanzamt-smoke-{uuid.uuid4()}",
            sender_email=contact_email,
            subject="Finanzamt P1 smoke",
            body_preview="",
            has_attachments=False,
            matching_reasons={"mail_direction": "received", "recipient_addresses": ["smoke@askb.eu"]},
        )
        db.add(item)
        db.flush()

        result = apply_identity_first_resolution(
            db,
            item=item,
            sender_email=contact_email,
            sender_name="Steuer Prüfer",
            subject=item.subject,
            body_preview="",
            signature_text=None,
            attachment_names=[],
            recipient_hints=["smoke@askb.eu"],
            mailbox=item.mailbox,
            direction="received",
            has_attachments=False,
        )
        _assert(result.get("state") == "resolved", result)
        _assert(item.entity_kind == "mandant", item.entity_kind)
        _assert(str(item.prematch_entity_id or "") == str(mandant.id), item.prematch_entity_id)
        from app.services.mail_stage_matching_contract import normalize_matching_reasons

        reasons = normalize_matching_reasons(dict(item.matching_reasons or {}))
        entscheidung = dict(reasons.get("entscheidung") or {})
        _assert(str(entscheidung.get("prematch_contact_id") or "") == str(contact.id), entscheidung)
        _assert(str(entscheidung.get("identity_selected_kind") or "") == "finanzamtkontakt", entscheidung)

        db.rollback()

    print("OK: finanzamt + finanzamt_contacts integrated in P1 UNION + identity apply")


if __name__ == "__main__":
    main()
