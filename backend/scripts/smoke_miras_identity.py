#!/usr/bin/env python3
"""Smoke: miras.s@wp.pl exact_email identity resolves to Sadowski Miroslaw."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.mail_stage import MailStageItem
from app.services.matchers.email_bool import (
    reapply_empty_identity_if_exact_email,
    resolve_identity_candidates,
)


def test_orphan_manual_override_reapplies() -> None:
    """Stale manual_override without prematch must not block exact_email P1."""
    db = SessionLocal()
    try:
        item = db.execute(
            select(MailStageItem)
            .where(
                MailStageItem.sender_email.ilike("miras.s@wp.pl"),
                MailStageItem.deleted_at.is_(None),
            )
            .order_by(MailStageItem.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if item is None:
            return
        item.matching_reasons = {"manual_override": True}
        item.prematch_entity_id = None
        item.prematch_label = None
        item.entity_kind = "subunternehmer"
        item.matching_status = "needs_review"
        assert reapply_empty_identity_if_exact_email(db, item, attachment_names=["faktura.pdf"])
        assert item.prematch_entity_id
        assert "sadowski" in str(item.prematch_label or "").lower()
        db.rollback()
    finally:
        db.close()


def main() -> int:
    db = SessionLocal()
    try:
        email = "miras.s@wp.pl"
        candidates = resolve_identity_candidates(
            db,
            sender_email=email,
            sender_name=None,
            subject=None,
            body_preview=None,
            signature_text=None,
            attachment_names=[],
        )
        exact = [
            c
            for c in candidates
            if str(c.get("matchtype") or c.get("source") or "") == "exact_email"
        ]
        assert exact, f"expected exact_email candidate for {email}"
        label = str(exact[0].get("label") or "").lower()
        assert "sadowski" in label, f"unexpected label: {exact[0].get('label')}"

        item = db.execute(
            select(MailStageItem)
            .where(
                MailStageItem.sender_email.ilike(email),
                MailStageItem.deleted_at.is_(None),
            )
            .order_by(MailStageItem.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if item is not None:
            reapply_empty_identity_if_exact_email(db, item, attachment_names=[])
            db.flush()
            assert item.prematch_entity_id, "prematch_entity_id should be set after reapply"
            print(
                f"smoke_miras_identity: stage_item={item.id} "
                f"prematch={item.prematch_label} entity_kind={item.entity_kind}"
            )
        else:
            print("smoke_miras_identity: no stage item (lookup-only OK)")
        print("smoke_miras_identity: OK")
    finally:
        db.close()
    test_orphan_manual_override_reapplies()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
