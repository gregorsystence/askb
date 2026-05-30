"""Read-only: list committed invoice rows whose physical file is missing on disk.

Diagnostic for the "Fehlende Rechnungen" issue. The file-write fix (_ensure_committed_file
in commit_invoice.py) prevents NEW orphans; this script only inventories the existing ones
and proposes a re-import path from the mailbox where possible. It makes NO changes.

Re-import feasibility: a row is re-importable when it still carries its source mailbox +
message id (mailbox + message_id_o365) — the original mail can be re-fetched.

Run: PYTHONPATH=/root/askb/backend python backend/scripts/list_orphaned_invoice_files.py
"""

from __future__ import annotations

import json
import sys

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document_invoice import DocumentInvoice
from app.services import document_file_resolver as file_resolver


def main() -> int:
    db = SessionLocal()
    try:
        rows = db.execute(
            select(DocumentInvoice)
            .where(DocumentInvoice.deleted_at.is_(None))
            .order_by(DocumentInvoice.invoice_date.desc().nullslast())
        ).scalars().all()

        orphaned: list[dict] = []
        for row in rows:
            try:
                resolved = file_resolver.resolve_invoice_file(db, row)
            except Exception:
                resolved = None
            exists = bool(resolved and resolved.exists and resolved.path)
            if exists:
                continue
            mailbox = str(getattr(row, "mailbox", "") or "").strip()
            message_id = str(getattr(row, "message_id_o365", "") or "").strip()
            orphaned.append(
                {
                    "id": str(row.id),
                    "invoice_nr": row.invoice_nr,
                    "invoice_date": row.invoice_date.isoformat() if row.invoice_date else None,
                    "sender": (row.sender_company or row.sender_name or "").strip() or None,
                    "sender_type": row.sender_type,
                    "content_hash": (row.content_hash or "")[:16] or None,
                    "file_path": row.file_path,
                    "mailbox": mailbox or None,
                    "message_id_o365": message_id or None,
                    "reimportable": bool(mailbox and message_id),
                }
            )

        reimportable = [o for o in orphaned if o["reimportable"]]
        not_reimportable = [o for o in orphaned if not o["reimportable"]]
        summary = {
            "invoices_scanned": len(rows),
            "orphaned_missing_file": len(orphaned),
            "reimportable_from_mailbox": len(reimportable),
            "not_reimportable": len(not_reimportable),
        }
        print(json.dumps({"summary": summary, "orphaned": orphaned}, ensure_ascii=False, indent=2))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
