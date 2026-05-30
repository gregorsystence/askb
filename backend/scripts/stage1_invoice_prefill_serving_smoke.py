"""Smoke: a staged invoice attachment must serve a non-empty invoice_prefill (lite mode).

Regression guard for the P0 prefill break:
  1) A duplicate invoice content_hash must not collapse the attachment payload to the
     minimal shape (which silently drops invoice_prefill).
  2) Lite serving must build a usable invoice prefill for invoice-like attachments even
     when the persisted preview cache is empty (e.g. fresh scan).

Run: PYTHONPATH=/root/askb/backend python backend/scripts/stage1_invoice_prefill_serving_smoke.py
"""

from __future__ import annotations

import sys

from sqlalchemy import text

from app.core.db import SessionLocal
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.api.routes.mail_stage import (
    INVOICE_CLASSIFICATIONS,
    _build_stage_attachment_list_payload,
    _resolve_local_file_by_hash,
)
from app.services.email_stage import _effective_doc_type_code as edt


def _filled(prefill: dict | None) -> int:
    return sum(1 for v in (prefill or {}).values() if str(v or "").strip() not in ("", "None"))


def main() -> int:
    db = SessionLocal()
    failures: list[str] = []
    checked = 0
    served = 0
    try:
        rows = db.execute(
            text(
                """
                SELECT a.id, a.mail_stage_item_id
                FROM mail_stage_attachments a
                JOIN mail_stage_items i ON i.id = a.mail_stage_item_id
                WHERE i.processing_state NOT IN ('committed', 'discarded')
                  AND a.ocr_status = 'done'
                LIMIT 800
                """
            )
        ).fetchall()

        for r in rows:
            a = db.get(MailStageAttachment, r._mapping["id"])
            it = db.get(MailStageItem, r._mapping["mail_stage_item_id"])
            if not a or not it:
                continue
            feats = a.extracted_features or {}
            code = edt(
                str(
                    feats.get("classification_hint")
                    or a.extracted_classification
                    or it.classification_type
                    or ""
                ).strip()
            )
            if code not in INVOICE_CLASSIFICATIONS:
                continue
            checked += 1
            # Mirror the real route: lite serving must not raise and must carry prefill.
            try:
                payload = _build_stage_attachment_list_payload(db, item=it, attachment=a, lite=True)
            except Exception as exc:  # pragma: no cover - guarded by smoke
                failures.append(f"lite payload raised for attachment {a.id}: {exc!r}")
                continue
            if _filled(payload.get("invoice_prefill")) > 0:
                served += 1
            else:
                failures.append(f"empty invoice_prefill (lite) for invoice attachment {a.id}")

        # Hash resolver must never raise even with duplicate invoice hashes.
        dup = db.execute(
            text(
                """
                SELECT content_hash
                FROM documents_invoices
                WHERE deleted_at IS NULL AND content_hash IS NOT NULL AND content_hash <> ''
                GROUP BY content_hash
                HAVING count(*) > 1
                LIMIT 5
                """
            )
        ).fetchall()
        for d in dup:
            h = d._mapping["content_hash"]
            try:
                _resolve_local_file_by_hash(db, file_hash=h)
            except Exception as exc:  # pragma: no cover - guarded by smoke
                failures.append(f"_resolve_local_file_by_hash raised on duplicate hash {h[:16]}: {exc!r}")

        print(f"invoice attachments checked={checked} served_prefill={served} dup_hash_groups={len(dup)}")
        if failures:
            print("SMOKE FAIL:")
            for f in failures[:20]:
                print("  -", f)
            return 1
        print("SMOKE OK: every staged invoice attachment serves invoice_prefill (lite); dup-hash safe")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
