"""Execute a 5-item subcontractor invoice batch commit E2E."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.mail_stage import MailStageItem
from app.services import email_stage


OUT_DIR = Path(__file__).resolve().parent / "output"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    db = SessionLocal()
    try:
        selected = db.execute(
            select(MailStageItem)
            .where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "staged",
                MailStageItem.classification_type == "subcontractor_invoice",
            )
            .order_by(MailStageItem.created_at.desc())
            .limit(5)
        ).scalars().all()
        selected_ids = [UUID(str(row.id)) for row in selected]
        batch_error = None
        try:
            batch_result = email_stage.batch_commit_stage_items(
                db,
                item_ids=selected_ids,
                batch_size=5,
                only_ready=True,
            )
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            batch_result = {
                "total_requested": len(selected_ids),
                "total_processed": 0,
                "total_failed": len(selected_ids),
                "remaining": None,
                "chunks": [],
            }
            batch_error = str(exc)[:600]
        details = [
            {
                "item_id": str(row.id),
                "subject": row.subject,
                "matching_status": row.matching_status,
                "processing_state": row.processing_state,
            }
            for row in selected
        ]
        payload = {
            "generated_at": datetime.now(UTC).isoformat(),
            "selected_count": len(selected_ids),
            "selected_ids": [str(x) for x in selected_ids],
            "batch_result": batch_result,
            "batch_error": batch_error,
            "selected_items": details,
            "failed_reasons": {
                str(item_id): reason
                for chunk in list(batch_result.get("chunks") or [])
                for item_id, reason in dict(chunk.get("failed_reasons") or {}).items()
            },
            "ok": len(selected_ids) == 5 and int(batch_result.get("total_failed") or 0) == 0 and not batch_error,
        }
    finally:
        db.close()

    json_path = OUT_DIR / f"mailstage_batch5_e2e_{ts}.json"
    md_path = OUT_DIR / f"mailstage_batch5_e2e_{ts}.md"
    latest_path = OUT_DIR / "mailstage_batch5_e2e_latest.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# Mail-Stage Batch-5 E2E",
        "",
        f"- generated_at: `{payload['generated_at']}`",
        f"- selected_count: `{payload['selected_count']}`",
        f"- total_processed: `{payload['batch_result'].get('total_processed')}`",
        f"- total_failed: `{payload['batch_result'].get('total_failed')}`",
        f"- total_requested: `{payload['batch_result'].get('total_requested')}`",
        f"- remaining: `{payload['batch_result'].get('remaining')}`",
        f"- batch_error: `{payload.get('batch_error')}`",
        f"- failed_reasons: `{json.dumps(payload.get('failed_reasons') or {}, ensure_ascii=False)}`",
        f"- ok: `{payload['ok']}`",
        "",
    ]
    md = "\n".join(lines)
    md_path.write_text(md, encoding="utf-8")
    latest_path.write_text(md, encoding="utf-8")
    print(str(md_path))


if __name__ == "__main__":
    main()
