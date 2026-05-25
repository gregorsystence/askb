#!/usr/bin/env python3
"""Smoke: entity rematch must not leave emailteam on attachment mails; commit gate removed."""
from __future__ import annotations

import sys
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services.email_stage import (
    _assert_classification_allowed_for_entity,
    _sync_item_attachments_after_item_patch,
)


def main() -> int:
    db = SessionLocal()
    try:
        _assert_classification_allowed_for_entity(
            db,
            code="emailteam",
            entity_kind="subunternehmer",
        )

        item = MailStageItem(
            sender_email="thomas@example.com",
            subject="Sicherheitsunterweisung BASF",
            has_attachments=True,
            classification_type="emailteam",
            entity_kind="mandant",
            prematch_entity_id=str(uuid.uuid4()),
            matching_status="matched",
            processing_state="staged",
            matching_reasons={},
        )
        att = MailStageAttachment(
            attachment_name="Sicherheitsunterweisung-BASF.pdf",
            extracted_classification="first_aid_certificate",
            ocr_status="done",
            ocr_text="Ersthelfer Bescheinigung BASF",
            extracted_features={
                "classification_hint": "first_aid_certificate",
                "invoices_text_original": "Ersthelfer Bescheinigung BASF",
            },
        )
        item.entity_kind = "subunternehmer"
        item.prematch_entity_id = str(uuid.uuid4())
        item.prematch_label = "Thomas Bäumel"
        with patch("app.services.email_stage.list_stage_attachments", return_value=[att]), patch(
            "app.services.email_stage._refresh_attachment_preview_cache"
        ):
            _sync_item_attachments_after_item_patch(
                db,
                item=item,
                patch={"entity_kind": "subunternehmer", "prematch_entity_id": item.prematch_entity_id},
            )

        if str(item.classification_type or "") == "emailteam":
            print("FAIL: classification_type still emailteam after entity rematch")
            return 1
        if str(item.classification_type or "") != "first_aid_certificate":
            print(f"FAIL: expected first_aid_certificate, got {item.classification_type!r}")
            return 1

        mail_class = str((item.matching_reasons or {}).get("mail_classification") or "")
        if mail_class != "emailcontractors":
            print(f"FAIL: expected mail_classification emailcontractors, got {mail_class!r}")
            return 1

        print("smoke_entity_rematch_attachment_classification: OK")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
