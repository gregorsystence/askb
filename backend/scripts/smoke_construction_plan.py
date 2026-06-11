#!/usr/bin/env python3
"""Smoke test: construction_plan detection + metadata extraction.

Tests the 12 stage attachments from the HVAC/Großtanklager message
(subject "AW: Bestellung", stage_item_id 27efd26d-...) against the new
_is_construction_plan gate and _extract_plan_meta extraction.

Also tests that classify_attachment_after_text returns "construction_plan"
for these documents (pre-check bypasses the mail-subject-driven heuristic).

Run:
  cd backend && ./.venv/bin/python scripts/smoke_construction_plan.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services.matchers.bool_additional_documents_files import (
    _extract_plan_meta,
    _is_construction_plan,
)
from app.services.matchers.classify_attachment import classify_attachment_after_text

STAGE_ITEM_ID = "27efd26d-41b5-4642-81ae-7013f2aa80c3"
MAIL_SUBJECT = "AW: Bestellung"  # the problematic subject that caused purchase_order misclassification


def main() -> int:
    db = SessionLocal()
    try:
        item = db.get(MailStageItem, STAGE_ITEM_ID)
        if item is None:
            print(f"SKIP: stage_item {STAGE_ITEM_ID} not in DB (not yet staged)")
            return 0

        atts = (
            db.query(MailStageAttachment)
            .filter(MailStageAttachment.mail_stage_item_id == STAGE_ITEM_ID)
            .all()
        )
        print(f"Stage item: {item.subject!r}")
        print(f"Attachments: {len(atts)}")
        print()

        passed = 0
        failed = 0
        for att in atts:
            features = att.extracted_features or {}
            text_de = features.get("translation_text_de") or att.ocr_text or ""
            text_lo = text_de.lower()
            fname_lo = att.attachment_name.lower()

            is_plan = _is_construction_plan(text_lo, fname_lo)
            meta = _extract_plan_meta(text_de) if is_plan else {}

            # Run full classify_attachment_after_text to confirm pre-check works
            result = classify_attachment_after_text(
                db=db,
                subject=MAIL_SUBJECT,
                sender=item.sender_email,
                body_hint=None,
                attachment_name=att.attachment_name,
                text_original=att.ocr_text,
                text_german=text_de or None,
            )
            classified_as = result.get("classification_hint")
            source = result.get("classification_source")

            ok = classified_as == "construction_plan"
            status = "OK" if ok else "FAIL"
            if ok:
                passed += 1
            else:
                failed += 1

            print(f"  [{status}] {att.attachment_name}")
            print(f"        is_plan={is_plan}, classified={classified_as!r} (src: {source})")
            if meta:
                print(f"        meta: sheet_no={meta.get('sheet_no')!r} "
                      f"rev={meta.get('revision_no')!r} "
                      f"ref={meta.get('project_ref', '')[:40]!r} "
                      f"date={meta.get('issue_date')!r}")
            print()

        print(f"smoke_construction_plan: {passed}/{passed+failed} OK")
        return 0 if failed == 0 else 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
