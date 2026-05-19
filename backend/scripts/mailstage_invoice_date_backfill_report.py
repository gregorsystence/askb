"""Run invoice_date backfill and write report."""
from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from app.core.db import SessionLocal
from app.services import document_invoices


OUT_DIR = Path(__file__).resolve().parent / "output"


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill invoice_date and write report")
    parser.add_argument("--limit", type=int, default=500)
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    db = SessionLocal()
    try:
        result = document_invoices.hydrate_missing_invoices(db, limit=max(1, min(int(args.limit), 5000)))
    finally:
        db.close()
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "limit": int(args.limit),
        **result,
    }
    json_path = OUT_DIR / f"mailstage_invoice_date_backfill_{ts}.json"
    md_path = OUT_DIR / f"mailstage_invoice_date_backfill_{ts}.md"
    latest_path = OUT_DIR / "mailstage_invoice_date_backfill_latest.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# Invoice-Date Backfill Report",
        "",
        f"- generated_at: `{payload['generated_at']}`",
        f"- processed: `{payload.get('processed', 0)}`",
        f"- updated: `{payload.get('updated', 0)}`",
        f"- skipped: `{payload.get('skipped', 0)}`",
        f"- ambiguous: `{payload.get('ambiguous', 0)}`",
        "",
    ]
    md = "\n".join(lines)
    md_path.write_text(md, encoding="utf-8")
    latest_path.write_text(md, encoding="utf-8")
    print(str(md_path))


if __name__ == "__main__":
    main()
