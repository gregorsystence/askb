"""IASP cleanup script — purge JSON-listed message IDs from all DB tables and disk.

Reads `backend/data/iasp_excluded_mails.json` and for each message_id_o365:
  - Hard-deletes from mail_stage_attachments / mail_stage_items (deadlock-safe retry)
  - Deletes from mail_to_classify
  - Hard-deletes from documents_emails (soft-delete column exists but we force-purge)
  - Reports counts per table

Optional --seed-from-stage: list current IASP-related stage/queue mails (via
detect_iasp_related) so the user can review candidates before bulk-excluding.
Does NOT auto-exclude — Phase 1 is manual_first.

Usage:
    cd backend
    .venv/bin/python scripts/iasp_cleanup_excluded.py                     # dry-run
    .venv/bin/python scripts/iasp_cleanup_excluded.py --apply             # purge
    .venv/bin/python scripts/iasp_cleanup_excluded.py --seed-from-stage   # review candidates
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, select, text
from app.core.db import SessionLocal
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.models.mail_to_classify import MailToClassify
from app.models.documents_email import DocumentsEmail
from app.services.iasp_exclude import detect_iasp_related, excluded_message_ids, load_excluded


def _hard_delete_stage_item(db, *, message_id: str) -> dict[str, int]:
    """Deadlock-safe delete of stage rows for a single message_id (message_id_o365 / message_id)."""
    counts = {"stage_items": 0, "stage_attachments": 0}
    for attempt in range(3):
        try:
            items = db.execute(
                select(MailStageItem).where(MailStageItem.message_id == message_id)
            ).scalars().all()
            if not items:
                break
            for item in items:
                res = db.execute(
                    delete(MailStageAttachment).where(
                        MailStageAttachment.mail_stage_item_id == item.id
                    )
                )
                counts["stage_attachments"] += res.rowcount or 0

            res = db.execute(
                delete(MailStageItem).where(MailStageItem.message_id == message_id)
            )
            counts["stage_items"] += res.rowcount or 0
            break
        except Exception as exc:
            from psycopg.errors import DeadlockDetected  # type: ignore[import]
            if not isinstance(exc.__cause__, DeadlockDetected) and "deadlock" not in str(exc).lower():
                raise
            db.rollback()
            if attempt == 2:
                raise
            time.sleep(0.15 * (attempt + 1))
    return counts


def run_cleanup(*, apply: bool) -> None:
    excluded = load_excluded()
    if not excluded:
        print("No excluded message IDs in JSON store — nothing to do.")
        return

    print(f"Excluded message IDs in JSON store: {len(excluded)}")

    totals: dict[str, int] = {
        "stage_items": 0,
        "stage_attachments": 0,
        "mail_to_classify": 0,
        "documents_emails": 0,
    }

    with SessionLocal() as db:
        for msg_id, meta in excluded.items():
            subject = meta.get("subject") or "(no subject)"
            sender = meta.get("sender_email") or "(unknown)"
            print(f"\n  message_id={msg_id!r} subject={subject!r} sender={sender!r}")

            # Stage rows
            items = db.execute(
                select(MailStageItem).where(MailStageItem.message_id == msg_id)
            ).scalars().all()
            if items:
                print(f"    → {len(items)} stage item(s) found")
            if apply and items:
                c = _hard_delete_stage_item(db, message_id=msg_id)
                db.commit()
                totals["stage_items"] += c["stage_items"]
                totals["stage_attachments"] += c["stage_attachments"]
                print(f"    [DELETED] stage_items={c['stage_items']} stage_attachments={c['stage_attachments']}")

            # mail_to_classify
            queue_rows = db.execute(
                select(MailToClassify).where(MailToClassify.message_id_o365 == msg_id)
            ).scalars().all()
            if queue_rows:
                print(f"    → {len(queue_rows)} mail_to_classify row(s) found")
            if apply and queue_rows:
                res = db.execute(
                    delete(MailToClassify).where(MailToClassify.message_id_o365 == msg_id)
                )
                db.commit()
                totals["mail_to_classify"] += res.rowcount or 0
                print(f"    [DELETED] mail_to_classify={res.rowcount}")

            # documents_emails (hard-delete ignoring soft-delete)
            email_rows = db.execute(
                select(DocumentsEmail).where(DocumentsEmail.message_id_o365 == msg_id)
            ).scalars().all()
            if email_rows:
                print(f"    → {len(email_rows)} documents_emails row(s) found")
            if apply and email_rows:
                res = db.execute(
                    text(
                        "DELETE FROM documents_emails WHERE message_id_o365 = :msg_id"
                    ),
                    {"msg_id": msg_id},
                )
                db.commit()
                totals["documents_emails"] += res.rowcount or 0
                print(f"    [DELETED] documents_emails={res.rowcount}")

    if apply:
        print(f"\n[SUMMARY] Purged: stage_items={totals['stage_items']} "
              f"stage_attachments={totals['stage_attachments']} "
              f"mail_to_classify={totals['mail_to_classify']} "
              f"documents_emails={totals['documents_emails']}")
    else:
        print("\n[DRY-RUN] No changes applied. Re-run with --apply to purge.")


def run_seed_from_stage() -> None:
    """List current IASP-related mails in stage/queue for user review."""
    print("=== IASP candidates in stage (iasp_related marker or detect_iasp_related match) ===")
    already_excluded = excluded_message_ids()

    with SessionLocal() as db:
        items = db.execute(select(MailStageItem)).scalars().all()
        candidates = []
        for item in items:
            if detect_iasp_related(item.subject, item.body_text or item.body_preview):
                candidates.append(item)

        if not candidates:
            print("  No IASP-related stage items found.")
            return

        print(f"  Found {len(candidates)} IASP-related stage items:")
        for item in candidates:
            excluded_flag = " [ALREADY EXCLUDED]" if item.message_id in already_excluded else ""
            print(f"  - id={item.id} msg_id={item.message_id!r} subject={item.subject!r} "
                  f"processing_state={item.processing_state!r}{excluded_flag}")

    # Also check queue
    with SessionLocal() as db:
        queue_rows = db.execute(select(MailToClassify)).scalars().all()
        queue_candidates = [r for r in queue_rows if detect_iasp_related(r.subject, None)]
        if queue_candidates:
            print(f"\n  Found {len(queue_candidates)} IASP-related mail_to_classify rows:")
            for r in queue_candidates:
                flag = " [ALREADY EXCLUDED]" if r.message_id_o365 in already_excluded else ""
                print(f"  - msg_id={r.message_id_o365!r} subject={r.subject!r}{flag}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="Apply the purge (default: dry-run)")
    parser.add_argument(
        "--seed-from-stage",
        action="store_true",
        help="List current IASP-related stage/queue mails for review (does NOT auto-exclude)",
    )
    args = parser.parse_args()

    if args.seed_from_stage:
        run_seed_from_stage()
    else:
        run_cleanup(apply=args.apply)


if __name__ == "__main__":
    main()
