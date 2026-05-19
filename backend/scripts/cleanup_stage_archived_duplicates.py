"""Mark staged mail-stage items as discarded when already archived.

Purpose:
- One-off data hygiene for historical rows that remained in Stage-1
  although the same mailbox/message_id already exists in archive projection.
"""
from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime

from sqlalchemy import exists, select

from app.core.db import SessionLocal
from app.models.documents_email import DocumentsEmail
from app.models.mail_stage import MailStageItem
from app.models.mail_storage import MailStorage


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Discard staged items that already exist in archive projection."
    )
    parser.add_argument("--apply", action="store_true", help="Persist changes (default dry-run).")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        staged_rows = db.execute(
            select(MailStageItem).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "staged",
                (
                    exists(
                        select(DocumentsEmail.id).where(
                            DocumentsEmail.mailbox == MailStageItem.mailbox,
                            DocumentsEmail.message_id_o365 == MailStageItem.message_id,
                            DocumentsEmail.deleted_at.is_(None),
                            DocumentsEmail.processing_state.in_(["matched_confirmed", "committed"]),
                        )
                    )
                    | exists(
                        select(MailStorage.id).where(
                            MailStorage.message_mailbox == MailStageItem.mailbox,
                            MailStorage.message_id_o365 == MailStageItem.message_id,
                            MailStorage.deleted_at.is_(None),
                            MailStorage.processing_state.in_(["matched_confirmed", "committed"]),
                        )
                    )
                ),
            )
        ).scalars().all()

        changed_ids: list[str] = []
        for row in staged_rows:
            row.processing_state = "discarded"
            row.matching_status = "duplicate"
            changed_ids.append(str(row.id))

        if args.apply:
            db.commit()
        else:
            db.rollback()

        print(
            json.dumps(
                {
                    "generated_at": datetime.now(UTC).isoformat(),
                    "dry_run": not args.apply,
                    "matched_staged_archived": len(staged_rows),
                    "changed_ids": changed_ids,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()

