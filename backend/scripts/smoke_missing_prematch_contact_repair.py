#!/usr/bin/env python3
"""Smoke: missing prematch_contact_id is repaired from exact_email kundenkontakt."""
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
    build_mail_matching_preview,
    reapply_missing_prematch_contact_if_exact_email,
)


def main() -> int:
    db = SessionLocal()
    try:
        item = db.execute(
            select(MailStageItem)
            .where(
                MailStageItem.sender_email.ilike("chiara.carroccio@exentec.net"),
                MailStageItem.deleted_at.is_(None),
            )
            .order_by(MailStageItem.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if item is None:
            print("SKIP: no exentec stage item")
            return 0

        item.entity_kind = "kunde"
        item.prematch_entity_id = item.prematch_entity_id or "d60bb845-2dc0-436b-b2ea-06154f33c5f1"
        item.matching_status = "matched"
        reasons = dict(item.matching_reasons or {})
        reasons.pop("prematch_contact_id", None)
        reasons.pop("prematch_contact_label", None)
        reasons["identity_candidates"] = [{"kind": "kundenkontakt"}]
        item.matching_reasons = reasons

        assert reapply_missing_prematch_contact_if_exact_email(db, item)
        contact_id = str(dict(item.matching_reasons or {}).get("prematch_contact_id") or "")
        assert contact_id, "expected prematch_contact_id after repair"
        preview = build_mail_matching_preview(db, item=item)
        assert preview["field_status"]["prematch_contact_id"] == "match"

        db.rollback()
        print("OK: missing prematch contact repaired for exentec")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
