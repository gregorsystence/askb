#!/usr/bin/env python3
"""Smoke: resolved Subunternehmer identity must map mail bucket to emailcontractors."""
from __future__ import annotations

import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.matchers.email_bool import (
    sync_mail_classification_from_entity,
)


def _item(*, mail_classification: str = "emailcustomers") -> SimpleNamespace:
    return SimpleNamespace(
        entity_kind="subunternehmer",
        prematch_entity_id=str(uuid.uuid4()),
        prematch_label="Drozdowski Wojciech",
        matching_status="matched",
        classification_type="a1_certificate",
        matching_reasons={
            "mail_classification": mail_classification,
            "mail_classification_source": "email_fallback:emailcustomers",
            "identity_source": "exact_email",
        },
        subject="Re: Anmeldung",
        body_preview="Hallo",
        sender_email="drozdowskiclub@gmail.com",
        mailbox="inbox",
    )


def main() -> int:
    item = _item()
    sync_mail_classification_from_entity(item, db=None)
    locked = str(dict(item.matching_reasons or {}).get("mail_classification") or "")
    assert locked == "emailcontractors", f"expected emailcontractors, got {locked!r}"
    assert dict(item.matching_reasons or {}).get("mail_classification_entity_lock") is True

    wrong = _item(mail_classification="email_organisation")
    sync_mail_classification_from_entity(wrong, db=None)
    assert (
        str(dict(wrong.matching_reasons or {}).get("mail_classification") or "") == "emailcontractors"
    ), "entity lock must replace email_organisation for subunternehmer"

    print("smoke_subunternehmer_mail_bucket: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
