#!/usr/bin/env python3
"""Smoke: sent-mail kunde row must reapply prematch_contact from counterparty recipient."""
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
                MailStageItem.deleted_at.is_(None),
                MailStageItem.entity_kind == "kunde",
                MailStageItem.prematch_label.ilike("%Exentec%"),
                MailStageItem.sender_email.ilike("%askb%"),
            )
            .order_by(MailStageItem.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if item is None:
            print("SKIP: no sent-mail Exentec kunde stage item")
            return 0

        reasons = dict(item.matching_reasons or {})
        from app.services.mail_stage_matching_contract import clear_entscheidung_keys, read_legacy_flat

        clear_entscheidung_keys(
            item,
            ["prematch_contact_id", "prematch_contact_label", "mandant_contact_id"],
        )

        assert reapply_missing_prematch_contact_if_exact_email(db, item), "reapply failed"
        contact_id = str(read_legacy_flat(item).get("prematch_contact_id") or "").strip()
        assert contact_id, "prematch_contact_id missing after reapply"

        preview = build_mail_matching_preview(db, item=item)
        assert preview.get("prematch_contact_id") == contact_id
        assert preview["field_status"]["prematch_contact_id"] == "match", preview["field_status"]

        db.rollback()
        print("OK: kunde sent-mail counterparty contact reapply")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
