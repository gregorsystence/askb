"""One-time cleanup: exclude + hard-delete existing IASP stage items.

Checks subject/body OR attachment filename (NOT OCR text, to avoid false
positives on subcontractor invoices that merely reference IASP as a client).

Usage:
    cd backend
    .venv/bin/python scripts/iasp_autoclean_existing_stage.py          # dry-run
    .venv/bin/python scripts/iasp_autoclean_existing_stage.py --apply  # execute
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.models.mail_to_classify import MailToClassify
from app.services.iasp_exclude import (
    _IASP_TOKENS,
    add_iasp_exclusion,
    is_iasp_excluded,
)


def _matches_iasp(item: MailStageItem, att_names: list[str]) -> bool:
    """Return True when subject/body or an attachment filename matches an IASP token."""
    blob = f"{item.subject or ''}\n{item.body_text or item.body_preview or ''}".lower()
    if any(tok in blob for tok in _IASP_TOKENS):
        return True
    fname_blob = " ".join(att_names).lower()
    return any(tok in fname_blob for tok in _IASP_TOKENS)


def main(apply: bool) -> None:
    verb = "APPLY" if apply else "DRY-RUN"
    print(f"=== IASP autoclean ({verb}) ===")

    with SessionLocal() as db:
        items = db.execute(
            select(MailStageItem).where(MailStageItem.deleted_at.is_(None))
        ).scalars().all()

        hits = 0
        for item in items:
            atts = db.execute(
                select(MailStageAttachment).where(
                    MailStageAttachment.mail_stage_item_id == item.id,
                    MailStageAttachment.deleted_at.is_(None),
                )
            ).scalars().all()
            att_names = [a.attachment_name for a in atts if a.attachment_name]

            if not _matches_iasp(item, att_names):
                continue

            hits += 1
            already = is_iasp_excluded(item.message_id)
            print(
                f"  {'[SKIP already excluded] ' if already else ''}IASP item: "
                f"id={item.id} subject={item.subject!r} sender={item.sender_email}"
            )

            if not apply:
                continue

            if not already:
                add_iasp_exclusion(
                    mailbox=item.mailbox or "",
                    message_id_o365=item.message_id,
                    subject=item.subject,
                    sender_email=item.sender_email,
                    reason="autoclean_existing_stage",
                )

            db.execute(
                delete(MailStageAttachment).where(
                    MailStageAttachment.mail_stage_item_id == item.id
                )
            )
            db.execute(
                delete(MailStageItem).where(MailStageItem.id == item.id)
            )
            db.execute(
                delete(MailToClassify).where(
                    MailToClassify.message_id_o365 == item.message_id
                )
            )
            db.commit()
            print(f"    → deleted stage item + {len(atts)} attachment(s) + queue row")

        print(f"\nTotal IASP matches: {hits}")
        if not apply and hits:
            print("Re-run with --apply to execute deletions.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    main(apply=args.apply)
