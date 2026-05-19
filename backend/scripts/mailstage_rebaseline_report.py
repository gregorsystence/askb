"""Generate a reproducible Mail-Stage rebaseline report."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select, text

from app.core.db import SessionLocal
from app.models.document import Document
from app.models.document_invoice import DocumentInvoice
from app.models.mail_stage import MailStageAttachment, MailStageItem, MailStageRun


OUT_DIR = Path(__file__).resolve().parent / "output"


def _column_exists(db, table_name: str, column_name: str) -> bool:
    row = db.execute(
        text(
            """
            SELECT 1
            FROM information_schema.columns
            WHERE table_name = :table_name
              AND column_name = :column_name
            LIMIT 1
            """
        ),
        {"table_name": table_name, "column_name": column_name},
    ).first()
    return bool(row)


def _latest_run_metrics(db) -> dict:
    run = db.execute(
        select(MailStageRun).where(MailStageRun.deleted_at.is_(None)).order_by(MailStageRun.created_at.desc()).limit(1)
    ).scalar_one_or_none()
    if run is None:
        return {"has_run": False}
    item_count = int(
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.run_id == run.id,
            )
        ).scalar_one()
        or 0
    )
    ready_count = int(
        db.execute(
            text(
                """
                SELECT count(*)
                FROM mail_stage_items i
                WHERE i.deleted_at IS NULL
                  AND i.run_id = :run_id
                  AND coalesce(i.matching_status, '') = 'matched'
                  AND coalesce(i.classification_type, '') <> 'other'
                  AND EXISTS (
                    SELECT 1
                    FROM mail_stage_attachments a
                    WHERE a.mail_stage_item_id = i.id
                      AND a.deleted_at IS NULL
                  )
                """
            ),
            {"run_id": str(run.id)},
        ).scalar_one()
        or 0
    )
    pending_attachments = int(
        db.execute(
            select(func.count(MailStageAttachment.id))
            .join(MailStageItem, MailStageAttachment.mail_stage_item_id == MailStageItem.id)
            .where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.run_id == run.id,
                MailStageAttachment.deleted_at.is_(None),
                MailStageAttachment.ocr_status.in_(["queued", "processing", "failed"]),
            )
        ).scalar_one()
        or 0
    )
    return {
        "has_run": True,
        "run_id": str(run.id),
        "run_status": run.status,
        "items": item_count,
        "ready_proxy_count": ready_count,
        "pending_attachments": pending_attachments,
        "sync_percent_proxy": round((ready_count / item_count) * 100.0, 2) if item_count else 0.0,
    }


def _reset_verification(db) -> dict:
    stage_runs = int(db.execute(select(func.count(MailStageRun.id)).where(MailStageRun.deleted_at.is_(None))).scalar_one() or 0)
    stage_items = int(
        db.execute(select(func.count(MailStageItem.id)).where(MailStageItem.deleted_at.is_(None))).scalar_one() or 0
    )
    stage_attachments = int(
        db.execute(select(func.count(MailStageAttachment.id)).where(MailStageAttachment.deleted_at.is_(None))).scalar_one() or 0
    )
    invoices = int(
        db.execute(select(func.count(DocumentInvoice.id)).where(DocumentInvoice.deleted_at.is_(None))).scalar_one() or 0
    )
    docs = int(db.execute(select(func.count(Document.id)).where(Document.deleted_at.is_(None))).scalar_one() or 0)
    return {
        "stage_runs": stage_runs,
        "stage_items": stage_items,
        "stage_attachments": stage_attachments,
        "documents": docs,
        "documents_invoices": invoices,
        "is_clean_reset_state": all(x == 0 for x in (stage_runs, stage_items, stage_attachments, docs, invoices)),
    }


def _storage_metrics(db) -> dict:
    root = Path("/root/askb/datastore/rechnungseingang")
    supplier_root = root / "lieferant"
    subcontractor_root = root / "subunternehmer"
    rows = db.execute(
        select(Document)
        .join(DocumentInvoice, DocumentInvoice.document_id == Document.id)
        .where(Document.deleted_at.is_(None), DocumentInvoice.deleted_at.is_(None))
        .order_by(Document.created_at.desc())
        .limit(250)
    ).scalars().all()
    under_target = 0
    with_new_filename = 0
    for doc in rows:
        fp = str(doc.file_path or "")
        if fp.startswith(str(root)):
            under_target += 1
        if str(doc.new_filename or "").strip():
            with_new_filename += 1
    return {
        "target_root": str(root),
        "supplier_root_exists": supplier_root.exists(),
        "subcontractor_root_exists": subcontractor_root.exists(),
        "invoice_docs_sampled": len(rows),
        "invoice_docs_under_target_root": under_target,
        "invoice_docs_with_new_filename": with_new_filename,
    }


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    ts = now.strftime("%Y%m%dT%H%M%SZ")
    db = SessionLocal()
    try:
        schema = {
            "documents.new_filename": _column_exists(db, "documents", "new_filename"),
            "documents.sharepoint_copy_status": _column_exists(db, "documents", "sharepoint_copy_status"),
            "documents_invoices.invoice_date": _column_exists(db, "documents_invoices", "invoice_date"),
        }
        latest_run = _latest_run_metrics(db)
        reset = _reset_verification(db)
        storage = _storage_metrics(db)
        report = {
            "generated_at": now.isoformat(),
            "schema_checks": schema,
            "latest_run_metrics": latest_run,
            "reset_verification": reset,
            "storage_metrics": storage,
        }
    finally:
        db.close()

    json_path = OUT_DIR / f"mailstage_rebaseline_report_{ts}.json"
    md_path = OUT_DIR / f"mailstage_rebaseline_report_{ts}.md"
    latest_path = OUT_DIR / "mailstage_rebaseline_latest.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# Mail-Stage Rebaseline Report",
        "",
        f"- generated_at: `{report['generated_at']}`",
        "",
        "## Schema Checks",
        *(f"- {k}: `{'PASS' if v else 'FAIL'}`" for k, v in report["schema_checks"].items()),
        "",
        "## Latest Run Metrics",
        f"- has_run: `{report['latest_run_metrics'].get('has_run')}`",
        f"- run_id: `{report['latest_run_metrics'].get('run_id')}`",
        f"- run_status: `{report['latest_run_metrics'].get('run_status')}`",
        f"- items: `{report['latest_run_metrics'].get('items')}`",
        f"- ready_proxy_count: `{report['latest_run_metrics'].get('ready_proxy_count')}`",
        f"- pending_attachments: `{report['latest_run_metrics'].get('pending_attachments')}`",
        f"- sync_percent_proxy: `{report['latest_run_metrics'].get('sync_percent_proxy')}`",
        "",
        "## Reset Verification",
        f"- stage_runs: `{report['reset_verification']['stage_runs']}`",
        f"- stage_items: `{report['reset_verification']['stage_items']}`",
        f"- stage_attachments: `{report['reset_verification']['stage_attachments']}`",
        f"- documents: `{report['reset_verification']['documents']}`",
        f"- documents_invoices: `{report['reset_verification']['documents_invoices']}`",
        f"- clean_reset_state: `{report['reset_verification']['is_clean_reset_state']}`",
        "",
        "## Storage Metrics",
        f"- target_root: `{report['storage_metrics']['target_root']}`",
        f"- supplier_root_exists: `{report['storage_metrics']['supplier_root_exists']}`",
        f"- subcontractor_root_exists: `{report['storage_metrics']['subcontractor_root_exists']}`",
        f"- invoice_docs_sampled: `{report['storage_metrics']['invoice_docs_sampled']}`",
        f"- invoice_docs_under_target_root: `{report['storage_metrics']['invoice_docs_under_target_root']}`",
        f"- invoice_docs_with_new_filename: `{report['storage_metrics']['invoice_docs_with_new_filename']}`",
        "",
    ]
    md = "\n".join(lines)
    md_path.write_text(md, encoding="utf-8")
    latest_path.write_text(md, encoding="utf-8")
    print(str(md_path))


if __name__ == "__main__":
    main()
