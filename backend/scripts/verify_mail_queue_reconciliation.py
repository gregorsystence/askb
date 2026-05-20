#!/usr/bin/env python3
"""Verify mail_to_classify queue is consistent with documents_emails committed SoT."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models.documents_email import DocumentsEmail
from app.models.mail_stage import MailStageRun
from app.models.mail_to_classify import MailToClassify
from app.services.email_stage import _COMMITTED_EMAIL_STATES, _is_mail_committed


def _latest_mailbox_read_report(reports_dir: Path) -> dict | None:
    if not reports_dir.is_dir():
        return None
    files = sorted(reports_dir.glob("mailbox_read_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return None
    try:
        return json.loads(files[0].read_text(encoding="utf-8"))
    except Exception:
        return None


def main() -> int:
    settings = get_settings()
    mailbox = str(settings.ms_graph_mailbox_user or "kai@askb.eu").strip()
    db = SessionLocal()
    violations: list[str] = []

    try:
        queue_rows = db.execute(
            select(MailToClassify).where(MailToClassify.mailbox == mailbox)
        ).scalars().all()

        running_run_ids = set(
            db.execute(
                select(MailStageRun.id).where(
                    MailStageRun.mailbox == mailbox,
                    MailStageRun.status == "running",
                    MailStageRun.deleted_at.is_(None),
                )
            ).scalars().all()
        )

        for row in queue_rows:
            message_id = str(row.message_id_o365 or "").strip()
            if not message_id:
                continue
            if _is_mail_committed(db, mailbox=mailbox, message_id=message_id):
                violations.append(
                    f"queue_row_committed_conflict queue_id={row.id} message_id={message_id[:48]} status={row.status}"
                )
            if str(row.status or "") == "staged" and not _is_mail_committed(db, mailbox=mailbox, message_id=message_id):
                active_staging = (
                    str(row.status or "") == "staging"
                    and row.stage_item_id is not None
                    and row.stage_item_id  # noqa: SIM114
                )
                if row.stage_item_id and running_run_ids:
                    from app.models.mail_stage import MailStageItem

                    stage_item = db.get(MailStageItem, row.stage_item_id)
                    if stage_item and stage_item.deleted_at is None and stage_item.run_id in running_run_ids:
                        active_staging = True
                if not active_staging:
                    violations.append(
                        f"queue_staged_without_committed queue_id={row.id} message_id={message_id[:48]}"
                    )

        committed_count = db.execute(
            select(DocumentsEmail.id).where(
                DocumentsEmail.mailbox == mailbox,
                DocumentsEmail.deleted_at.is_(None),
                DocumentsEmail.processing_state.in_(_COMMITTED_EMAIL_STATES),
            )
        ).all()

        report = _latest_mailbox_read_report(ROOT / "scripts" / "reports")
        report_ok = bool((report or {}).get("reconciliation_ok"))
        if report is None:
            violations.append("missing_mailbox_read_report")
        elif not report_ok:
            violations.append(f"latest_mailbox_read_reconciliation_ok=false report={report.get('mailbox')}")

        summary = {
            "mailbox": mailbox,
            "queue_total": len(queue_rows),
            "documents_emails_committed": len(committed_count),
            "violations": violations,
            "latest_report_reconciliation_ok": report_ok if report else None,
            "ok": len(violations) == 0,
        }
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0 if summary["ok"] else 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
