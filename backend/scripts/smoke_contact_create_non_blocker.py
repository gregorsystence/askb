"""Smoke: contact_create_suggested must not block commit when contact is resolved (Wiatr)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.mail_stage import MailStageItem
from app.services.email_stage import _reconcile_matching_blockers
from app.services.matchers.email_bool import build_mail_matching_preview


def _session():
    url = open("/root/askb/backend/.env").read().split("DATABASE_URL=")[1].split("\n")[0].strip().strip('"')
    return sessionmaker(bind=create_engine(url))()


def test_resolved_contact_not_commit_blocker() -> None:
    db = _session()
    item = MailStageItem(
        entity_kind="subunternehmer",
        matching_status="matched",
        classification_type="emailcontractors",
        prematch_entity_id="00000000-0000-0000-0000-000000000001",
    )
    item.matching_reasons = {
        "prematch_contact_id": "00000000-0000-0000-0000-000000000002",
        "contact_create_suggested": True,
        "commit_eligible": False,
        "mail_classification": "emailcontractors",
    }
    _reconcile_matching_blockers(item)
    preview = build_mail_matching_preview(db, item=item)
    assert preview["commit_eligible"] is True, preview
    assert preview["contact_create_suggested"] is False, preview
    assert "contact_create_suggested" not in preview.get("match_gaps", []), preview
    db.close()


if __name__ == "__main__":
    test_resolved_contact_not_commit_blocker()
    print("smoke_contact_create_non_blocker_ok")
