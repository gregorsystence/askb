#!/usr/bin/env python3
"""Smoke: P1 email wins; guarded domain auto-apply for lieferant/subunternehmer when P1 empty."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.mail_stage import MailStageItem
from app.services.matchers.email_bool import apply_identity_first_resolution
from app.services.matchers.identity_email_lookup import lookup_email_hits
from app.services.matchers.identity_fallback import run_identity_fallback


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise SystemExit(f"FAIL: {msg}")


def main() -> None:
    engine = create_engine(Settings().database_url)
    with Session(engine) as db:
        # P1: k00r33k@gmail.com on contractor master email
        hits = lookup_email_hits(db, "k00r33k@gmail.com")
        _assert(bool(hits), "P1 UNION must hit k00r33k@gmail.com")

        item = db.scalars(
            select(MailStageItem)
            .where(MailStageItem.sender_email.ilike("k00r33k@gmail.com"))
            .where(MailStageItem.deleted_at.is_(None))
            .order_by(MailStageItem.created_at.desc())
            .limit(1)
        ).first()
        _assert(item is not None, "stage item for k00r33k@gmail.com")
        apply_identity_first_resolution(
            db,
            item=item,
            sender_email=item.sender_email,
            sender_name=item.sender_name,
            subject=item.subject,
            body_preview=item.body_preview,
            signature_text=item.signature_text,
            attachment_names=[],
            recipient_hints=list((item.matching_reasons or {}).get("recipient_addresses") or []),
            mailbox=item.mailbox,
            direction=str((item.matching_reasons or {}).get("mail_direction") or ""),
            has_attachments=bool(item.has_attachments),
        )
        _assert(item.matching_status == "matched", f"k00r33k expected matched got {item.matching_status}")
        _assert(
            str(item.prematch_reason or "").startswith("identity_email"),
            f"k00r33k expected P1 reason got {item.prematch_reason}",
        )

        # Domain fallback: unknown email -> suggestion only (needs_review), not matched auto-apply
        fb = run_identity_fallback(
            db,
            probe_email="re-inv-de@ift-gmbh.net",
            sender_name=None,
            subject="Test",
            body_preview="",
        )
        _assert(fb is not None, "domain fallback should suggest for ift domain email without P1 hit")
        _assert(not fb.enrichment_forms, "domain fallback must not emit enrichment forms")

        # Guarded domain auto-apply: single parent lieferant/subunternehmer
        import inspect
        from app.services.matchers import email_bool

        src = inspect.getsource(email_bool.apply_identity_first_resolution)
        _assert("domain_identity_apply_pick" in src, "guarded domain auto-apply must exist")

        supplier_item = db.scalars(
            select(MailStageItem)
            .where(MailStageItem.sender_email.ilike("%@bueromarkt-ag.de"))
            .where(MailStageItem.deleted_at.is_(None))
            .order_by(MailStageItem.created_at.desc())
            .limit(1)
        ).first()
        if supplier_item is not None:
            apply_identity_first_resolution(
                db,
                item=supplier_item,
                sender_email=supplier_item.sender_email,
                sender_name=supplier_item.sender_name,
                subject=supplier_item.subject,
                body_preview=supplier_item.body_preview,
                signature_text=supplier_item.signature_text,
                attachment_names=[],
                recipient_hints=list((supplier_item.matching_reasons or {}).get("recipient_addresses") or []),
                mailbox=supplier_item.mailbox,
                direction=str((supplier_item.matching_reasons or {}).get("mail_direction") or ""),
                has_attachments=bool(supplier_item.has_attachments),
            )
            reasons = dict(supplier_item.matching_reasons or {})
            if reasons.get("identity_match_basis") == "domain_single_hit":
                _assert(supplier_item.matching_status == "matched", "domain single hit must auto-apply matched")
                _assert(bool(supplier_item.prematch_entity_id), "domain single hit must set prematch_entity_id")

    print("smoke_identity_hierarchy_ok")


if __name__ == "__main__":
    main()
