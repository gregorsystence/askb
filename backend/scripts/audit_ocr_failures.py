#!/usr/bin/env python3
"""Audit OCR failure buckets for stage attachments."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.models.mail_stage import MailStageAttachment
from app.services.ocr_failure_utils import build_ocr_alert, build_ocr_failure_breakdown, probe_openai_live_status


def main() -> int:
    engine = create_engine(get_settings().database_url)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        rows = db.execute(
            select(MailStageAttachment).where(
                MailStageAttachment.deleted_at.is_(None),
                MailStageAttachment.ocr_status == "failed",
            )
        ).scalars().all()
        flag_rows: list[list[str]] = []
        sample_ids: list[str] = []
        for att in rows:
            features = att.extracted_features if isinstance(att.extracted_features, dict) else {}
            flags = [str(x) for x in list(features.get("analysis_flags") or [])]
            flag_rows.append(flags)
            if len(sample_ids) < 5:
                sample_ids.append(str(att.id))
        breakdown = build_ocr_failure_breakdown(flag_rows)
        live = probe_openai_live_status(force=True)
        alert = build_ocr_alert(breakdown, sample_attachment_ids=sample_ids, live_openai=live)
        print(f"audit_ocr_failures: failed={len(rows)}")
        print(f"openai_live: {live.get('detail')}")
        for key, count in sorted(breakdown.items(), key=lambda item: (-item[1], item[0])):
            print(f"  {key}: {count}")
        if alert:
            print(f"alert: {alert.get('level')} {alert.get('code')} — {alert.get('message')}")
        quota = int(breakdown.get("vision_quota_429") or 0)
        if quota >= max(3, len(rows) // 2) and not live.get("quota_ok"):
            return 2
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
