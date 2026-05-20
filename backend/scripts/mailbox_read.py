#!/usr/bin/env python3
"""Nightly mailbox metadata scan: diff vs documents_emails, UPSERT mail_to_classify."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.services.email_stage import get_or_create_mailbox_state, sync_mailbox_to_classify_queue
from app.services.graph_mail import GraphMailClient, GraphMailError


def _parse_since(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


def main() -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Mailbox metadata scan → mail_to_classify queue")
    parser.add_argument("--mailbox", default=settings.ms_graph_mailbox_user or "kai@askb.eu")
    parser.add_argument("--apply", action="store_true", help="Persist queue changes (default: dry-run)")
    parser.add_argument("--full", action="store_true", help="Scan full mailbox (ignore delta since)")
    parser.add_argument("--since", default=None, help="ISO datetime delta cutoff")
    args = parser.parse_args()

    mailbox = str(args.mailbox or "").strip()
    if not mailbox:
        print("mailbox required", file=sys.stderr)
        return 2

    since = None if args.full else _parse_since(args.since)
    db = SessionLocal()
    try:
        if since is None and not args.full:
            state = get_or_create_mailbox_state(db, mailbox=mailbox)
            since = _parse_since(state.last_seen_received_at)

        client = GraphMailClient()
        report = sync_mailbox_to_classify_queue(
            db,
            mailbox=mailbox,
            client=client,
            apply=bool(args.apply),
            full=bool(args.full),
            since=since,
        )
        ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        report_dir = ROOT / "scripts" / "reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        report_path = report_dir / f"mailbox_read_{ts}.json"
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps({"report_path": str(report_path), **report}, indent=2, ensure_ascii=False))
        return 0
    except GraphMailError as exc:
        print(f"graph_error: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
