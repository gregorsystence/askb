#!/usr/bin/env python3
"""Backfill mail_to_classify.direction and documents_invoices.invoice_type (audit/apply).

Usage:
  PYTHONPATH=/root/askb/backend python scripts/repair_mail_direction_backfill.py
  PYTHONPATH=/root/askb/backend python scripts/repair_mail_direction_backfill.py --apply
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document_invoice import DocumentInvoice
from app.models.documents_email import DocumentsEmail
from app.models.mail_to_classify import MailToClassify

SENT_FOLDER_MARKERS = ("sent items", "gesendet", "/sent/")


def _infer_direction_from_folder(folder_path: str | None) -> str | None:
    low = str(folder_path or "").lower()
    if any(marker in low for marker in SENT_FOLDER_MARKERS):
        return "sent"
    if low and "inbox" in low:
        return "received"
    return None


def _infer_queue_direction(row: MailToClassify) -> str:
    from_folder = _infer_direction_from_folder(row.source_folder_path)
    if from_folder:
        return from_folder
    sender = str(row.sender_email or "").strip().lower()
    mailbox = str(row.mailbox or "").strip().lower()
    if sender and mailbox and sender == mailbox:
        return "sent"
    return "received"


def _infer_invoice_type(row: DocumentInvoice) -> str:
    if row.sender_type == "mandant":
        return "outgoing"
    mailbox = str(row.mailbox or "").strip().lower()
    sender = str(row.sender_email or "").strip().lower()
    if mailbox and sender == mailbox:
        return "outgoing"
    return "incoming"


def repair(*, apply: bool = False) -> dict:
    stats = {
        "queue_scanned": 0,
        "queue_fixed": 0,
        "invoice_scanned": 0,
        "invoice_fixed": 0,
        "email_scanned": 0,
        "email_fixed": 0,
        "issues": [],
    }
    with SessionLocal() as db:
        queue_rows = db.execute(select(MailToClassify)).scalars().all()
        for row in queue_rows:
            stats["queue_scanned"] += 1
            expected = _infer_queue_direction(row)
            if str(row.direction or "") != expected:
                stats["issues"].append(
                    {
                        "kind": "queue_direction",
                        "id": str(row.id),
                        "message_id": row.message_id_o365,
                        "before": row.direction,
                        "after": expected,
                        "folder": row.source_folder_path,
                    }
                )
                if apply:
                    row.direction = expected
                stats["queue_fixed"] += 1

        invoice_rows = db.execute(
            select(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None))
        ).scalars().all()
        for row in invoice_rows:
            stats["invoice_scanned"] += 1
            expected = _infer_invoice_type(row)
            if str(row.invoice_type or "") != expected:
                stats["issues"].append(
                    {
                        "kind": "invoice_type",
                        "id": str(row.id),
                        "invoice_nr": row.invoice_nr,
                        "before": row.invoice_type,
                        "after": expected,
                        "sender_type": row.sender_type,
                    }
                )
                if apply:
                    row.invoice_type = expected
                stats["invoice_fixed"] += 1

        email_rows = db.execute(
            select(DocumentsEmail).where(DocumentsEmail.deleted_at.is_(None))
        ).scalars().all()
        for row in email_rows:
            stats["email_scanned"] += 1
            sender = str(row.sender_email or "").strip().lower()
            mailbox = str(row.mailbox or "").strip().lower()
            expected = "sent" if sender and mailbox and sender == mailbox else "received"
            if str(row.direction or "") != expected:
                stats["issues"].append(
                    {
                        "kind": "email_direction",
                        "id": str(row.id),
                        "before": row.direction,
                        "after": expected,
                    }
                )
                if apply:
                    row.direction = expected
                stats["email_fixed"] += 1

        if apply:
            db.commit()
    return stats


def main() -> None:
    apply = "--apply" in sys.argv
    stats = repair(apply=apply)
    mode = "APPLIED" if apply else "AUDIT"
    print(f"=== {mode} ===")
    print(json.dumps({k: v for k, v in stats.items() if k != "issues"}, indent=2))
    print(f"issue_count={len(stats['issues'])}")
    if not apply:
        for issue in stats["issues"][:30]:
            print(json.dumps(issue, ensure_ascii=False))
        if len(stats["issues"]) > 30:
            print(f"... and {len(stats['issues']) - 30} more")


if __name__ == "__main__":
    main()
