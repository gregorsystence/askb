#!/usr/bin/env python3
"""Audit stage attachments for text-first OCR invariant violations."""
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


def _flags(att: MailStageAttachment) -> list[str]:
    features = att.extracted_features if isinstance(att.extracted_features, dict) else {}
    return [str(x) for x in list(features.get("analysis_flags") or [])]


def main() -> int:
    engine = create_engine(get_settings().database_url)
    Session = sessionmaker(bind=engine)
    db = Session()
    violations: list[str] = []
    try:
        rows = db.execute(
            select(MailStageAttachment).where(MailStageAttachment.deleted_at.is_(None)).limit(5000)
        ).scalars().all()
        for att in rows:
            flags = _flags(att)
            flag_set = set(flags)

            if "pdf_textlayer_detected" in flag_set and "vision_attempted_text_missing" in flag_set:
                violations.append(f"B textlayer_with_vision_attempt attachment={att.id}")
            if "vision_skipped_text_present" in flag_set and "vision_attempted_text_missing" in flag_set:
                violations.append(f"D skipped_and_attempted attachment={att.id}")
            if any(f == "vision_gate:text_available_vision_not_required" for f in flags) and (
                "vision_attempted_text_missing" in flag_set or "local_ocr_attempted" in flag_set
            ):
                violations.append(f"E gate_available_but_scan_ocr attachment={att.id}")

        print(f"audit_ocr_text_first: scanned={len(rows)} violations={len(violations)}")
        for sample in violations[:25]:
            print(f"  - {sample}")
        if len(violations) > 25:
            print(f"  ... and {len(violations) - 25} more")
        return 1 if violations else 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
