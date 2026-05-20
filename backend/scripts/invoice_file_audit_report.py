"""Audit invoice file paths, mail links, duplicates, and orphan PDFs.

Usage:
    PYTHONPATH=/root/askb/backend python scripts/invoice_file_audit_report.py
    PYTHONPATH=/root/askb/backend python scripts/invoice_file_audit_report.py --include-deleted --verify-hash
"""
from __future__ import annotations

import argparse
import json
import sys

from app.core.db import SessionLocal
from app.services.invoice_file_storage import audit_invoice_rows


def _print_human(report: dict) -> None:
    summary = report.get("summary") or {}
    print("=== Invoice File Audit ===")
    print(f"Rows checked: {summary.get('rows_checked', 0)}")
    print(f"Status counts: {summary.get('status_counts')}")
    print(f"Duplicate groups: {summary.get('duplicate_groups', 0)}")
    print(f"Orphan files on disk: {summary.get('orphan_file_count', 0)}")
    rows = report.get("rows") or []
    print(f"\n--- Datei auf Disk (alle Zeilen, max 50) ---")
    for row in rows[:50]:
        resolved = row.get("resolved_path") or {}
        file_exists = resolved.get("exists")
        print(
            f"  {row.get('invoice_id')} | nr={row.get('invoice_nr') or '—'} | "
            f"file_exists={file_exists} | status={row.get('status')} | path={resolved.get('path') or '—'}"
        )
    missing = report.get("missing_files") or []
    print(f"\n--- Missing / broken file links ({len(missing)}) ---")
    for row in missing[:50]:
        resolved = row.get("resolved_path") or {}
        print(
            f"  {row.get('invoice_id')} | nr={row.get('invoice_nr') or '—'} | "
            f"status={row.get('status')} | path={resolved.get('path') or '—'}"
        )
    if len(missing) > 50:
        print(f"  ... +{len(missing) - 50} more")
    orphans = report.get("orphan_files") or []
    if orphans:
        print(f"\n--- Orphan PDF sample ({min(len(orphans), 20)}) ---")
        for path in orphans[:20]:
            print(f"  {path}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--include-deleted", action="store_true")
    parser.add_argument("--verify-hash", action="store_true")
    parser.add_argument("--json-only", action="store_true")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        report = audit_invoice_rows(
            db,
            include_deleted=bool(args.include_deleted),
            verify_hash=bool(args.verify_hash),
        )
    finally:
        db.close()

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not args.json_only:
        print()
        _print_human(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
