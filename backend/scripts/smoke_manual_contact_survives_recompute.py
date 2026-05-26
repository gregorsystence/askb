#!/usr/bin/env python3
"""Smoke: manual_contact_override keeps user-selected contact through identity firm pick + recompute."""
from __future__ import annotations

import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.models.mail_stage import MailStageItem, MailStageRun
from app.services.mail_stage_matching_contract import (
    ensure_abgleich_snapshot,
    read_legacy_flat,
    write_entscheidung,
)
from app.services.matchers.email_bool import (
    _apply_identity_pick_to_stage_item,
    recompute_item_matching,
)


def main() -> int:
    db = SessionLocal()
    try:
        entity_id = str(uuid.uuid4())
        contact_id = str(uuid.uuid4())
        run = MailStageRun(
            id=uuid.uuid4(),
            mailbox="smoke@askb.local",
            status="done",
            mode="full",
        )
        db.add(run)
        db.flush()
        item = MailStageItem(
            id=uuid.uuid4(),
            run_id=run.id,
            mailbox="smoke@askb.local",
            message_id=f"smoke-contact-lock-{uuid.uuid4()}",
            sender_email="sender@example.com",
            subject="Manual contact lock",
            classification_type="emailcustomers",
            entity_kind="kunde",
            prematch_entity_id=entity_id,
            prematch_label="Manual Kunde",
            matching_status="matched",
            matching_score=1.0,
            matching_reasons={"abgleich": {}, "entscheidung": {}},
        )
        db.add(item)
        db.commit()
        ensure_abgleich_snapshot(
            item,
            probe_emails=["sender@example.com"],
            counterparty_emails=["sender@example.com"],
            identity_candidates=[
                {
                    "kind": "kundenkontakt",
                    "entity_id": str(uuid.uuid4()),
                    "label": "Auto Kontakt",
                    "score": 1.0,
                    "source": "exact_email",
                    "parent_entity_id": entity_id,
                    "parent_entity_kind": "kunde",
                    "identity_match_basis": {"entity": {"id": entity_id, "kind": "kunde"}},
                }
            ],
        )
        write_entscheidung(
            item,
            {
                "manual_contact_override": True,
                "prematch_contact_id": contact_id,
                "prematch_contact_label": "Manual Kontakt",
            },
        )
        db.commit()
        firm_pick = {
            "kind": "kunde",
            "entity_id": entity_id,
            "label": "Manual Kunde",
            "score": 1.0,
            "source": "exact_email",
            "identity_match_basis": {"entity": {"id": entity_id, "kind": "kunde", "company_name": "Manual Kunde"}},
        }
        _apply_identity_pick_to_stage_item(db, item, firm_pick, [firm_pick])
        reasons = read_legacy_flat(item)
        assert str(reasons.get("prematch_contact_id") or "") == contact_id, reasons

        recompute_item_matching(db, item)
        db.commit()
        db.refresh(item)
        reasons = read_legacy_flat(item)
        assert str(reasons.get("prematch_contact_id") or "") == contact_id, reasons
        assert reasons.get("manual_contact_override") is True, reasons
        db.rollback()
        print("OK: manual contact survives firm pick + recompute")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
