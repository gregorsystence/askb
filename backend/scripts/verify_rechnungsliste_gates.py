"""Verify Rechnungsliste Migration V2 gates G1–G5 and optional stage-empty check.

Usage:
    PYTHONPATH=/root/askb/backend python scripts/verify_rechnungsliste_gates.py
    PYTHONPATH=/root/askb/backend python scripts/verify_rechnungsliste_gates.py --message-id-o365 <id>
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from app.core.db import SessionLocal
from app.services.invoice_file_storage import verify_committed_stage_empty, verify_rechnungsliste_gates


def _report_path() -> Path:
    ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    root = Path(__file__).resolve().parent / "reports"
    root.mkdir(parents=True, exist_ok=True)
    return root / f"verify_gates_{ts}.json"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--message-id-o365", default="", help="Optional post-commit stage-empty check.")
    args = parser.parse_args()

    db = SessionLocal()
    report: dict = {"generated_at": datetime.now(UTC).isoformat()}
    try:
        report["gates"] = verify_rechnungsliste_gates(db)
        if args.message_id_o365.strip():
            report["stage_empty"] = verify_committed_stage_empty(db, message_id_o365=args.message_id_o365.strip())
    finally:
        db.close()

    out_path = _report_path()
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\nReport written to {out_path}")

    gates = report.get("gates") or {}
    stage_ok = report.get("stage_empty", {}).get("pass", True)
    all_pass = bool(gates.get("all_gates_pass")) and stage_ok
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
