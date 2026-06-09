"""Fix contractor email mismatches that prevent entity matching in Stage-1.

Three contractors sent invoices from email addresses not stored in the DB,
so the email-based prematch always misses them and leaves entity_kind='unknown'.

Fixes:
  - Wilczewski: typo in primary email (lukaswilczewski81 → lukaszwilczewski81)
  - Walewski:   add mwalewski@hotmail.com as contractor_email_alt_1
  - Kata:       add dawidkata@proton.me as contractor_email_alt_1

After patching the contractor records the 5 affected stage items are wiped
so the mails re-enter the queue with status='pending' and will be correctly
matched on the next scan run.

Usage:
    cd backend
    .venv/bin/python scripts/fix_contractor_email_mismatch.py           # dry-run
    .venv/bin/python scripts/fix_contractor_email_mismatch.py --apply   # execute
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, select, update
from app.core.db import SessionLocal
from app.models.contractor import Contractor
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.models.mail_to_classify import MailToClassify

# ── Email patches ──────────────────────────────────────────────────────────────

EMAIL_FIXES = [
    {
        "description": "Wilczewski — fix typo in primary email",
        "match_field": "contractor_email",
        "match_value": "lukaswilczewski81@gmail.com",
        "patch_field": "contractor_email",
        "patch_value": "lukaszwilczewski81@gmail.com",
    },
    {
        "description": "Walewski — add mwalewski@hotmail.com as alt_1",
        "match_field": "contractor_email",
        "match_value": "mwalewski81@gmail.com",
        "patch_field": "contractor_email_alt_1",
        "patch_value": "mwalewski@hotmail.com",
    },
    {
        "description": "Kata — add dawidkata@proton.me as alt_1",
        "match_field": "contractor_email",
        "match_value": "katadawid18@gmail.com",
        "patch_field": "contractor_email_alt_1",
        "patch_value": "dawidkata@proton.me",
    },
]

# ── Stage sender emails to wipe + re-queue ─────────────────────────────────────

RESTAGE_SENDER_EMAILS = {
    "lukaszwilczewski81@gmail.com",
    "mwalewski@hotmail.com",
    "dawidkata@proton.me",
}


def run(*, apply: bool) -> None:
    tag = "[APPLY]" if apply else "[DRY-RUN]"

    with SessionLocal() as db:
        # ── Step 1: Patch contractor email records ─────────────────────────────
        print(f"\n{tag} === Step 1: Contractor email patches ===")
        for fix in EMAIL_FIXES:
            col = getattr(Contractor, fix["match_field"], None)
            row = db.execute(
                select(Contractor).where(col == fix["match_value"])
            ).scalar_one_or_none()

            if row is None:
                print(f"  SKIP (not found): {fix['description']}")
                continue

            current = getattr(row, fix["patch_field"], None)
            if current == fix["patch_value"]:
                print(f"  SKIP (already set): {fix['description']}")
                continue

            print(f"  {tag} {fix['description']}")
            print(f"    {fix['patch_field']}: {current!r} → {fix['patch_value']!r}")
            if apply:
                setattr(row, fix["patch_field"], fix["patch_value"])

        if apply:
            db.commit()
            print(f"  {tag} Contractor records saved.")

        # ── Step 2: Wipe stage items + reset queue rows ───────────────────────
        print(f"\n{tag} === Step 2: Wipe stage items + reset mail_to_classify ===")
        items = db.execute(
            select(MailStageItem).where(
                MailStageItem.sender_email.in_(RESTAGE_SENDER_EMAILS),
                MailStageItem.processing_state == "staged",
            )
        ).scalars().all()

        print(f"  Found {len(items)} stage item(s) to wipe:")
        for item in items:
            print(f"    id={item.id} sender={item.sender_email!r} subject={item.subject!r}")

        if not items:
            print("  Nothing to wipe.")
            return

        if apply:
            for item in items:
                # 1. Attachments first (avoids FK cascade issues)
                res = db.execute(
                    delete(MailStageAttachment).where(
                        MailStageAttachment.mail_stage_item_id == item.id
                    )
                )
                print(f"    Deleted {res.rowcount} attachment(s) for item {item.id}")

                # 2. Stage item
                db.execute(delete(MailStageItem).where(MailStageItem.id == item.id))

                # 3. Reset queue row so it re-ingests on next scan
                res2 = db.execute(
                    update(MailToClassify)
                    .where(MailToClassify.message_id_o365 == item.message_id)
                    .values(status="pending", last_error=None)
                )
                print(f"    Reset queue row: rowcount={res2.rowcount} (msg_id={item.message_id[:40]}…)")

            db.commit()
            print(f"\n  {tag} Stage wipe + queue reset complete.")
        else:
            print(f"\n  {tag} Would delete {len(items)} stage items and reset their queue rows to 'pending'.")
            print("  Re-run with --apply to execute.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--apply", action="store_true", help="Execute (default: dry-run)")
    args = parser.parse_args()
    run(apply=args.apply)


if __name__ == "__main__":
    main()
