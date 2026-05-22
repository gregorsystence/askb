"""Re-run OCR/analysis for stage attachments (e.g. PNG invoice images).

Usage:
  PYTHONPATH=backend python3 backend/scripts/repair_stage_attachment_ocr.py \\
    --message-id 'AAMkAGE4…FU6w68AAA=' --force
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services.email_stage import _analyze_attachment, list_stage_attachments


def _ocr_len(att: MailStageAttachment) -> int:
    return len(str(att.ocr_text or "").strip())


def _flag_snapshot(att: MailStageAttachment) -> list[str]:
    features = dict(att.extracted_features or {})
    return [str(flag) for flag in list(features.get("analysis_flags") or [])]


def main() -> None:
    parser = argparse.ArgumentParser(description="Repair stage attachment OCR via _analyze_attachment.")
    parser.add_argument("--message-id", required=True, help="Graph message_id of the stage item")
    parser.add_argument("--force", action="store_true", help="Force re-analysis even when text exists")
    parser.add_argument("--apply", action="store_true", help="Persist changes (default dry-run)")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        item = db.execute(
            select(MailStageItem).where(
                MailStageItem.message_id == args.message_id,
                MailStageItem.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if not item:
            print(f"No stage item for message_id={args.message_id}")
            return

        attachments = list_stage_attachments(db, item.id)
        if not attachments:
            print(f"No attachments for stage item {item.id}")
            return

        print(f"item_id={item.id} subject={item.subject!r} attachments={len(attachments)}")
        for att in attachments:
            before_len = _ocr_len(att)
            before_flags = _flag_snapshot(att)
            print(
                f"  before attachment={att.attachment_name!r} ocr_len={before_len} "
                f"ocr_status={att.ocr_status} flags={before_flags}"
            )
            if not args.apply:
                continue
            _analyze_attachment(db, item=item, att=att, force=bool(args.force))
            db.flush()
            after_len = _ocr_len(att)
            after_flags = _flag_snapshot(att)
            print(
                f"  after  attachment={att.attachment_name!r} ocr_len={after_len} "
                f"ocr_status={att.ocr_status} flags={after_flags}"
            )
        if args.apply:
            db.commit()
            print("committed")
        else:
            print("dry-run (pass --apply to persist)")
    finally:
        db.close()


if __name__ == "__main__":
    main()
