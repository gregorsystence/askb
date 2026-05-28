"""One-shot cleanup: remove Postausgang/Sent from mail_stage + mail_to_classify."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.services.email_stage import purge_blocked_folder_stage_and_queue


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Execute deletes (default: dry-run)")
    parser.add_argument("--mailbox", default=None, help="Limit to one mailbox")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        report = purge_blocked_folder_stage_and_queue(
            db,
            mailbox=args.mailbox,
            apply=bool(args.apply),
        )
    finally:
        db.close()

    print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
    if not args.apply:
        print("\nDry-run only. Re-run with --apply to delete matched rows.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
