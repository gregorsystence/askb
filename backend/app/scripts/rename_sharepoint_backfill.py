"""Backfill SharePoint rename for already-imported documents.

Only processes documents with safe linkage:
- documents.sharepoint_item_id is set
- notes contains sharepoint_drive_id

Dry-run by default; use --apply to execute remote renames.
"""
from __future__ import annotations

import argparse
import sys
from uuid import UUID

from app.core.db import SessionLocal
from app.services.document_rename_sync import apply_sync, preview_candidates


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backfill SharePoint rename for imported docs.")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply remote rename (default: dry-run).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional max number of documents to process.",
    )
    parser.add_argument(
        "--after-document-id",
        type=UUID,
        default=None,
        help="Resume after this document id.",
    )
    args = parser.parse_args(argv)

    with SessionLocal() as db:
        candidates = preview_candidates(
            db,
            limit=args.limit or 200,
            after_document_id=args.after_document_id,
        )
    print(f"[rename-backfill] candidates={len(candidates)} dry_run={not args.apply}")
    if not candidates:
        return 0

    if not args.apply:
        for c in candidates:
            print(
                f"[dry-run] {c.document_id} "
                f"db='{c.db_filename}' sp='{c.sharepoint_filename or '—'}' -> '{c.target_name}'",
            )
        return 0

    with SessionLocal() as db:
        outcome = apply_sync(
            db,
            document_ids=[c.document_id for c in candidates],
            limit=args.limit or 200,
            after_document_id=args.after_document_id,
        )
    for row in outcome["results"]:
        print(
            f"[{row['status']}] {row['document_id']} "
            f"db='{row['db_filename_before']}' sp='{row['sharepoint_filename_before'] or '—'}' "
            f"-> '{row['target_name']}' ({row['message']})"
        )
    print(
        f"[rename-backfill] done applied={outcome['applied']} "
        f"skipped={outcome['skipped']} failed={outcome['failed']} mode=apply",
    )
    return 0 if outcome["failed"] == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
