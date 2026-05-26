#!/usr/bin/env python3
"""Smoke: abgleich.identity_candidates stays stable across recompute_item_matching."""
from __future__ import annotations

import copy
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.models.mail_stage import MailStageItem, MailStageRun
from app.services.mail_stage_matching_contract import probe_fingerprint, read_abgleich, read_legacy_flat
from app.services.matchers.email_bool import recompute_item_matching


def main() -> int:
    db = SessionLocal()
    try:
        run = MailStageRun(
            id=uuid.uuid4(),
            mailbox="smoke@askb.local",
            status="done",
            mode="full",
        )
        db.add(run)
        db.flush()
        fp = probe_fingerprint(["sender@example.com"])
        frozen_candidates = [
            {
                "kind": "kunde",
                "entity_id": str(uuid.uuid4()),
                "label": "Frozen Kunde",
                "score": 1.0,
                "source": "exact_email",
                "identity_match_basis": {"entity": {"kind": "kunde"}},
            }
        ]
        item = MailStageItem(
            id=uuid.uuid4(),
            run_id=run.id,
            mailbox="smoke@askb.local",
            message_id=f"smoke-abgleich-{uuid.uuid4()}",
            sender_email="sender@example.com",
            subject="Smoke abgleich immutable",
            classification_type="sonstiges",
            entity_kind="unknown",
            matching_status="needs_review",
            matching_reasons={
                "abgleich": {
                    "version": 1,
                    "probe_fingerprint": fp,
                    "probe_emails": ["sender@example.com"],
                    "counterparty_emails": ["sender@example.com"],
                    "mail_direction": "received",
                    "identity_candidates": frozen_candidates,
                },
                "entscheidung": {"identity_source": "exact_email"},
            },
        )
        db.add(item)
        db.commit()
        before = copy.deepcopy(read_abgleich(item))
        recompute_item_matching(db, item)
        db.commit()
        db.refresh(item)
        after = read_abgleich(item)
        assert before.get("probe_fingerprint") == after.get("probe_fingerprint"), "probe fingerprint changed"
        assert before.get("identity_candidates") == after.get("identity_candidates"), "identity_candidates mutated"
        flat = read_legacy_flat(item)
        assert flat.get("identity_candidates") == before.get("identity_candidates"), "legacy flat lost candidates"
        db.rollback()
        print("OK: abgleich immutable across recompute")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
