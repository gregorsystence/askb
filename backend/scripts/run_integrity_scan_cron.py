#!/usr/bin/env python3
"""Cron entry: integrity scan (full or delta)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.db import SessionLocal
from app.services.document_integrity.integrity_scanner import run_scan
from app.services.document_integrity.types import ScanMode


def main() -> int:
    parser = argparse.ArgumentParser(description="Run document integrity scan")
    parser.add_argument("--mode", choices=("full", "delta"), default="delta")
    args = parser.parse_args()
    db = SessionLocal()
    try:
        result = run_scan(db, mode=ScanMode(args.mode))
    finally:
        db.close()
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("status") in {"done", "already_running"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
