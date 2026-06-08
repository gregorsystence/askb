"""One-shot cleanup script: remove split-PDF stage items and re-queue them.

Finds all mail_stage_items that are NOT committed but carry ≥1 attachment
whose name matches the ``_pNN`` split-fragment pattern.  For each such item:

  1. Collect all local file paths (storage_path on mail_stage_attachments).
  2. Delete the local files (bounded to the stage raw-email root for safety).
  3. Hard-delete mail_stage_attachments and mail_stage_items rows.
  4. Reset the corresponding mail_to_classify row to status='pending' so the
     next scan run re-ingests the mail cleanly from Graph.

Usage
-----
Dry-run (default — prints what would happen, touches nothing)::

    cd backend
    .venv/bin/python scripts/cleanup_split_pdfs_reingest.py

Live run::

    cd backend
    .venv/bin/python scripts/cleanup_split_pdfs_reingest.py --apply
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Bootstrap: make sure the backend package is importable
# ---------------------------------------------------------------------------
_HERE = Path(__file__).resolve().parent
_BACKEND = _HERE.parent
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from sqlalchemy import delete, select, text, update  # noqa: E402

from app.core.db import SessionLocal  # noqa: E402
from app.models.mail_stage import MailStageAttachment, MailStageItem  # noqa: E402
from app.models.mail_to_classify import MailToClassify  # noqa: E402
from app.services.document_storage_path_registry import resolve_storage_directory  # noqa: E402

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_SPLIT_RE = re.compile(r"_p\d+\.[^.]+$", re.IGNORECASE)

# Statuses that must NOT be touched (already committed / skipped)
_TERMINAL_STATUSES = ("committed", "skipped")


def _stage_raw_root() -> Path:
    return resolve_storage_directory(None, ort="raw_email", create=False)


def _delete_files(paths: list[Path], *, dry_run: bool) -> tuple[int, int]:
    """Delete files that live inside the stage raw root.

    Returns (deleted_count, skipped_count).
    """
    root = _stage_raw_root().resolve()
    deleted = 0
    skipped = 0
    cleaned_dirs: set[Path] = set()

    for path in paths:
        try:
            resolved = Path(path).resolve()
            # Safety: only delete files inside the stage root
            if root not in resolved.parents and resolved != root:
                skipped += 1
                continue
            if not resolved.is_file():
                skipped += 1
                continue
            if dry_run:
                print(f"    [dry] would delete file: {resolved}")
            else:
                resolved.unlink(missing_ok=True)
                cleaned_dirs.add(resolved.parent)
            deleted += 1
        except Exception as exc:  # noqa: BLE001
            print(f"    [warn] could not delete {path}: {exc}")
            skipped += 1

    if not dry_run:
        for directory in sorted(cleaned_dirs, key=lambda p: len(p.parts), reverse=True):
            try:
                if directory.is_dir() and not any(directory.iterdir()):
                    directory.rmdir()
            except Exception:  # noqa: BLE001
                pass

    return deleted, skipped


def find_split_pdf_items(db) -> list[MailStageItem]:
    """Return stage items (not committed) that have ≥1 _pNN split fragment."""
    # Subquery: item IDs that have at least one split-fragment attachment
    split_item_ids = (
        select(MailStageAttachment.mail_stage_item_id)
        .where(
            MailStageAttachment.deleted_at.is_(None),
            MailStageAttachment.attachment_name.op("~*")(r"_p\d+\.[^.]+$"),
        )
        .distinct()
        .scalar_subquery()
    )

    items = db.execute(
        select(MailStageItem).where(
            MailStageItem.deleted_at.is_(None),
            MailStageItem.processing_state != "committed",
            MailStageItem.id.in_(split_item_ids),
        )
    ).scalars().all()
    return list(items)


def cleanup_item(db, item: MailStageItem, *, dry_run: bool) -> dict:
    """Process one stage item: collect paths, delete files, hard-delete rows, reset queue."""

    # --- Collect all attachment file paths ---
    paths_raw = db.execute(
        select(MailStageAttachment.storage_path, MailStageAttachment.attachment_name)
        .where(MailStageAttachment.mail_stage_item_id == item.id)
    ).fetchall()

    n_attachments = len(paths_raw)
    n_split = sum(1 for _, name in paths_raw if name and _SPLIT_RE.search(name))
    file_paths = [Path(str(r[0])) for r in paths_raw if r[0]]

    print(f"\n  Item: {item.subject!r}")
    print(f"    message_id : {item.message_id}")
    print(f"    stage_id   : {item.id}")
    print(f"    state      : {item.processing_state}")
    print(f"    attachments: {n_attachments} total, {n_split} split fragments")

    # --- Delete files ---
    del_count, skip_count = _delete_files(file_paths, dry_run=dry_run)
    print(f"    files      : {del_count} {'would be deleted' if dry_run else 'deleted'}, {skip_count} skipped")

    if not dry_run:
        # --- Hard-delete attachments (before item to avoid deadlock) ---
        for attempt in range(3):
            try:
                db.execute(
                    delete(MailStageAttachment).where(
                        MailStageAttachment.mail_stage_item_id == item.id
                    )
                )
                # --- Hard-delete stage item ---
                db.execute(
                    delete(MailStageItem).where(MailStageItem.id == item.id)
                )
                break
            except Exception as exc:
                from psycopg.errors import DeadlockDetected  # type: ignore[import]
                if not isinstance(getattr(exc, "__cause__", None), DeadlockDetected) and "deadlock" not in str(exc).lower():
                    raise
                db.rollback()
                if attempt == 2:
                    raise
                time.sleep(0.15 * (attempt + 1))
                print(f"    [warn] deadlock on attempt {attempt + 1}, retrying…")

        # --- Reset mail_to_classify ---
        result = db.execute(
            update(MailToClassify)
            .where(
                MailToClassify.message_id_o365 == item.message_id,
                MailToClassify.status.notin_(list(_TERMINAL_STATUSES)),
            )
            .values(status="pending", stage_item_id=None, last_error=None)
        )
        print(f"    queue rows reset: {result.rowcount}")
    else:
        print(f"    [dry] would hard-delete {n_attachments} attachment rows + stage item row")
        # Show what queue rows would be reset
        q_rows = db.execute(
            select(MailToClassify.id, MailToClassify.status)
            .where(
                MailToClassify.message_id_o365 == item.message_id,
                MailToClassify.status.notin_(list(_TERMINAL_STATUSES)),
            )
        ).fetchall()
        print(f"    [dry] would reset {len(q_rows)} queue row(s): {[r[1] for r in q_rows]}")

    return {
        "item_id": str(item.id),
        "subject": item.subject,
        "n_attachments": n_attachments,
        "n_split": n_split,
        "files_processed": del_count,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Remove split-PDF stage items and re-queue for Graph re-ingest.")
    parser.add_argument("--apply", action="store_true", help="Actually delete; default is dry-run.")
    args = parser.parse_args()
    dry_run = not args.apply

    mode = "DRY-RUN" if dry_run else "APPLY"
    print(f"\n{'=' * 60}")
    print(f"  cleanup_split_pdfs_reingest  [{mode}]")
    print(f"{'=' * 60}")

    with SessionLocal() as db:
        items = find_split_pdf_items(db)
        print(f"\nFound {len(items)} stage item(s) with split-PDF fragments.")

        if not items:
            print("Nothing to do.")
            return

        results = []
        for item in items:
            result = cleanup_item(db, item, dry_run=dry_run)
            results.append(result)

        if not dry_run:
            db.commit()
            print(f"\n{'=' * 60}")
            print(f"  Committed. {len(results)} item(s) removed and re-queued.")
        else:
            print(f"\n{'=' * 60}")
            print(f"  Dry-run complete. {len(results)} item(s) would be processed.")
            print("  Re-run with --apply to execute.")

    print(f"{'=' * 60}\n")


if __name__ == "__main__":
    main()
