#!/usr/bin/env python3
"""Smoke: exact_email kundenkontakt must set prematch_contact_id on identity pick."""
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
    apply_identity_first_resolution,
    build_mail_matching_preview,
)


def main() -> int:
    db = SessionLocal()
    try:
        email = "chiara.carroccio@exentec.net"
        item = db.execute(
            select(MailStageItem)
            .where(
                MailStageItem.sender_email.ilike(email),
                MailStageItem.deleted_at.is_(None),
            )
            .order_by(MailStageItem.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if item is None:
            print("SKIP: no stage item for", email)
            return 0

        item.entity_kind = "unknown"
        item.prematch_entity_id = None
        item.prematch_label = None
        item.matching_status = "needs_review"
        reasons = dict(item.matching_reasons or {})
        for key in list(reasons.keys()):
            if key.startswith("prematch_contact") or key.startswith("identity_"):
                reasons.pop(key, None)
        reasons["identity_candidates"] = [{"kind": "kundenkontakt", "entity_id": "probe"}]
        item.matching_reasons = reasons

        result = apply_identity_first_resolution(
            db,
            item=item,
            sender_email=item.sender_email,
            sender_name=item.sender_name,
            subject=item.subject,
            body_preview=item.body_text or item.body_preview,
            signature_text="",
            attachment_names=[],
            recipient_hints=[],
            mailbox="",
            direction="inbound",
            has_attachments=False,
        )
        assert result.get("state") == "resolved", result
        assert item.entity_kind == "kunde", item.entity_kind
        assert item.prematch_entity_id, "prematch_entity_id missing"

        reasons_after = dict(item.matching_reasons or {})
        contact_id = str(reasons_after.get("prematch_contact_id") or "").strip()
        assert contact_id, "prematch_contact_id must be set for kundenkontakt pick"
        assert reasons_after.get("identity_selected_kind") == "kundenkontakt"

        preview = build_mail_matching_preview(db, item=item)
        assert preview["field_status"]["prematch_contact_id"] == "match", preview["field_status"]
        assert preview.get("prematch_contact_id") == contact_id

        db.rollback()
        print("OK: kundenkontakt prematch_contact_id preserved")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
