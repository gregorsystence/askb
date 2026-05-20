"""Validate and repair Scheine file paths.

Usage:
    PYTHONPATH=/root/askb/backend python3 scripts/repair_scheine_file_paths.py
    PYTHONPATH=/root/askb/backend python3 scripts/repair_scheine_file_paths.py --apply
    PYTHONPATH=/root/askb/backend python3 scripts/repair_scheine_file_paths.py --audit-only --check-sharepoint
"""
from __future__ import annotations

import argparse
import json
import sys

from app.core.db import SessionLocal
from app.services.document_scheine_paths import audit_scheine_paths, repair_scheine_paths_batch


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--audit-only", action="store_true")
    parser.add_argument("--check-sharepoint", action="store_true")
    parser.add_argument("--limit", type=int, default=500)
    args = parser.parse_args()

    db = SessionLocal()
    try:
        if args.audit_only or not args.apply:
            report = audit_scheine_paths(
                db,
                sample_limit=args.limit,
                check_sharepoint=args.check_sharepoint,
            )
            print(json.dumps(report, ensure_ascii=False, indent=2))
            if args.audit_only:
                return 0
        repair = repair_scheine_paths_batch(db, limit=args.limit, apply=args.apply)
        print(json.dumps(repair, ensure_ascii=False, indent=2))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
