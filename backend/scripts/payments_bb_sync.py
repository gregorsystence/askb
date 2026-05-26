#!/usr/bin/env python3
"""CRON entry: sync BuchhaltungsButler payments into payments_to_classify."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.finanzen.entry import run_finanzen_action
from app.finanzen.payments.sync_bb import MIN_SYNC_DATE


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--from-date",
        default=None,
        help=f"Start date YYYY-MM-DD (default: {MIN_SYNC_DATE} on first/full sync)",
    )
    parser.add_argument(
        "--full-backfill",
        action="store_true",
        help=f"Re-fetch all transactions from --from-date or {MIN_SYNC_DATE}",
    )
    args = parser.parse_args()
    db = SessionLocal()
    try:
        result = run_finanzen_action(
            "payments.sync_bb",
            {
                "dry_run": args.dry_run,
                "date_from": args.from_date or (MIN_SYNC_DATE if args.full_backfill else None),
                "full_backfill": args.full_backfill,
            },
            db,
        )
        print(result)
        return 0 if not result.get("error") else 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
