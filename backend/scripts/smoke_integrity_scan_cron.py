#!/usr/bin/env python3
"""Smoke: integrity cron scan (requires migration 0096)."""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import inspect

from app.core.db import SessionLocal, engine
from app.services.document_integrity.integrity_scanner import build_audit_snapshot, run_scan
from app.services.document_integrity.types import ScanMode


def main() -> int:
    insp = inspect(engine)
    if "integrity_scan_runs" not in insp.get_table_names():
        print("SKIP: integrity_scan_runs table missing — run alembic upgrade head")
        return 0
    db = SessionLocal()
    try:
        result = run_scan(db, mode=ScanMode.delta)
        assert result.get("status") in {"done", "already_running"}
        snapshot = build_audit_snapshot(db)
        assert "run" in snapshot
        print("SMOKE_INTEGRITY_SCAN_CRON_OK")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
