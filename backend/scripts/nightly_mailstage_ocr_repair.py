#!/usr/bin/env python3
"""Nightly mail-stage OCR repair: local OCR first, optional vision fallback.

Deployment (shared server — target only ASKB, no broad process kills):

  # Dry-run
  /root/askb/backend/.venv/bin/python3 /root/askb/backend/scripts/nightly_mailstage_ocr_repair.py --dry-run

  # Requeue failed + repair (typical nightly window 04:00–06:00)
  /root/askb/backend/.venv/bin/python3 /root/askb/backend/scripts/nightly_mailstage_ocr_repair.py \\
    --requeue-failed --limit 200 --slow-limit 15 --batches 20 --sleep-seconds 2

Crontab example (root or askb user):
  0 4 * * * cd /root/askb/backend && .venv/bin/python3 scripts/nightly_mailstage_ocr_repair.py --requeue-failed >> /var/log/askb-ocr-repair.log 2>&1

Uses process_pending_attachment_enrichment(..., run_id=None) directly — not the HTTP enrich route.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.services.email_stage import process_pending_attachment_enrichment, soft_reset_stage_items


def main() -> int:
    parser = argparse.ArgumentParser(description="Nightly OCR repair for mail-stage attachments")
    parser.add_argument("--limit", type=int, default=200, help="Max attachments per batch")
    parser.add_argument("--slow-limit", type=int, default=15, help="Max scan-OCR (local/vision) per batch")
    parser.add_argument("--batches", type=int, default=20, help="Number of enrich batches")
    parser.add_argument("--sleep-seconds", type=float, default=2.0, help="Pause between batches")
    parser.add_argument("--requeue-failed", action="store_true", help="Requeue failed OCR before repair")
    parser.add_argument("--dry-run", action="store_true", help="Only print planned actions")
    args = parser.parse_args()

    if args.dry_run:
        print(
            f"dry-run: requeue={args.requeue_failed} batches={args.batches} "
            f"limit={args.limit} slow_limit={args.slow_limit}"
        )
        return 0

    db = SessionLocal()
    try:
        if args.requeue_failed:
            result = soft_reset_stage_items(db, include_archived=False, requeue_ocr_failed=True)
            print(f"requeue: {result}")
        total_processed = 0
        total_failed = 0
        for batch in range(max(1, args.batches)):
            out = process_pending_attachment_enrichment(
                db,
                limit=args.limit,
                slow_limit=args.slow_limit,
                run_id=None,
            )
            processed = int(out.get("processed") or 0)
            failed = int(out.get("failed") or 0)
            remaining = int(out.get("remaining") or 0)
            total_processed += processed
            total_failed += failed
            print(
                f"batch {batch + 1}/{args.batches}: processed={processed} failed={failed} "
                f"remaining={remaining} locked={out.get('locked')}"
            )
            if processed == 0 and remaining == 0:
                break
            if args.sleep_seconds > 0:
                time.sleep(args.sleep_seconds)
        print(f"done: total_processed={total_processed} total_failed={total_failed}")
        return 0 if total_failed == 0 else 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
