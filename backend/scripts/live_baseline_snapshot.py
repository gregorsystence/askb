#!/usr/bin/env python3
"""Read-only live DB baseline snapshot for ASKB phase acceptance."""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import func, select, text

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models.document_order import DocumentOrder
from app.models.mail_to_classify import MailToClassify
from app.models.refresh_token import RefreshToken


def main() -> int:
    settings = get_settings()
    mailbox = settings.ms_graph_mailbox_user or "kai@askb.eu"
    now = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    reports_dir = Path(__file__).resolve().parent / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    out_path = reports_dir / f"live_baseline_{now}.json"

    with SessionLocal() as db:
        queue_rows = db.execute(
            select(MailToClassify.status, func.count(MailToClassify.id))
            .where(MailToClassify.mailbox == mailbox)
            .group_by(MailToClassify.status)
        ).all()
        queue_counts = {str(status or "unknown"): int(count or 0) for status, count in queue_rows}

        cron_row = db.execute(
            text(
                """
                SELECT cron_enabled, cron_interval_minutes, next_run_at, last_seen_received_at, last_run_status
                FROM mail_stage_mailbox_states
                WHERE mailbox = :mailbox
                LIMIT 1
                """
            ),
            {"mailbox": mailbox},
        ).mappings().first()

        doc_types = db.execute(
            text(
                """
                SELECT code, storage_data_table
                FROM document_types
                WHERE deleted_at IS NULL
                  AND code IN ('purchase_order', 'bank_statement', 'contract', 'other_proof', 'other')
                ORDER BY code
                """
            )
        ).mappings().all()

        orders_count = db.execute(
            select(func.count()).select_from(DocumentOrder).where(DocumentOrder.deleted_at.is_(None))
        ).scalar_one()

        bank_count = db.execute(
            text("SELECT count(*) FROM documents_bank_statements WHERE deleted_at IS NULL")
        ).scalar_one()

        active_refresh = db.execute(
            select(func.count()).select_from(RefreshToken).where(
                RefreshToken.revoked_at.is_(None),
                RefreshToken.expires_at > func.now(),
            )
        ).scalar_one()

    snapshot = {
        "generated_at": datetime.now(UTC).isoformat(),
        "mailbox": mailbox,
        "mail_to_classify": queue_counts,
        "mail_to_classify_total_visible": sum(
            queue_counts.get(k, 0) for k in ("pending", "staging", "staged", "error")
        ),
        "mail_stage_mailbox_states": dict(cron_row) if cron_row else None,
        "document_types": [dict(row) for row in doc_types],
        "documents_orders_count": int(orders_count or 0),
        "documents_bank_statements_count": int(bank_count or 0),
        "active_refresh_tokens": int(active_refresh or 0),
    }
    out_path.write_text(json.dumps(snapshot, indent=2, default=str), encoding="utf-8")
    print(json.dumps(snapshot, indent=2, default=str))
    print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
