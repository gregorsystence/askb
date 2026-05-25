#!/usr/bin/env python3
"""Smoke: communication.microsoft.com subdomain resolves to Microsoft lieferant."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.services.matchers.email_bool import (
    apply_identity_first_resolution,
    email_domain_suffixes,
    extract_email_domain,
    pick_p1_identity_candidate,
    resolve_identity_candidates,
)
from app.services.matchers.identity_fallback import domain_identity_apply_pick


def main() -> int:
    email = "powerapps@communication.microsoft.com"
    domain = extract_email_domain(email)
    suffixes = email_domain_suffixes(domain)
    assert "microsoft.com" in suffixes, suffixes
    assert "communication.microsoft.com" in suffixes, suffixes

    db = SessionLocal()
    try:
        candidates = resolve_identity_candidates(
            db,
            sender_email=email,
            sender_name="Microsoft Power Apps",
            subject="Invoice notification",
            body_preview="Unsubscribe from notifications",
            signature_text="",
            attachment_names=[],
            direction="inbound",
            has_attachments=False,
        )
        assert candidates, "expected domain/pattern candidate"
        best, conflict = pick_p1_identity_candidate(candidates)
        assert not conflict, candidates
        assert best and str(best.get("kind") or "") == "lieferant", best
        assert domain_identity_apply_pick(candidates), candidates

        from app.models.mail_stage import MailStageItem

        item = MailStageItem(sender_email=email, entity_kind="unknown", matching_status="needs_review", matching_reasons={})
        result = apply_identity_first_resolution(
            db,
            item=item,
            sender_email=email,
            sender_name="Microsoft Power Apps",
            subject="Newsletter invoice",
            body_preview="Unsubscribe here",
            signature_text="",
            attachment_names=[],
            direction="inbound",
            has_attachments=False,
        )
        assert result.get("state") == "resolved", result
        assert item.entity_kind == "lieferant", item.entity_kind
        assert item.prematch_entity_id, "prematch_entity_id missing"
        db.rollback()
        print("OK: powerapps@communication.microsoft.com -> Microsoft lieferant")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
