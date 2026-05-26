"""BB invoice batch sync runs."""
from __future__ import annotations

import threading
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.models.finanzen import BbInvoiceSyncRun, BbInvoiceSyncRunItem
from app.services.buchhaltungsbutler_sync import actions as bb_sync_actions
from app.services.document_invoices import list_invoice_rows


def _invoice_ids_for_filters(db: Session, filters: dict) -> list:
    rows = list_invoice_rows(
        db,
        mandant_id=UUID(str(filters["mandant_id"])) if filters.get("mandant_id") else None,
        invoice_month=filters.get("invoice_month"),
        sender_type=filters.get("sender_type"),
        classification_status=filters.get("classification_status") or "finalized",
        invoice_correct=bool(filters.get("invoice_correct", True)),
        limit=int(filters.get("limit") or 200),
    )
    if filters.get("bb_present") is not None:
        want = bool(filters["bb_present"])
        rows = [row for row in rows if row.bb_present is want]
    if filters.get("bb_paid") is not None:
        want = bool(filters["bb_paid"])
        rows = [row for row in rows if row.bb_paid is want]
    return rows


def _execute_invoice_action(db: Session, *, invoice_id: UUID, action: str, dry_run: bool) -> dict[str, Any]:
    if action == "check_present":
        return bb_sync_actions.action_check_present(db, invoice_id=invoice_id).as_dict()
    if action == "pull_status":
        return bb_sync_actions.action_pull_status(db, invoice_id=invoice_id).as_dict()
    if action == "upload":
        return bb_sync_actions.action_upload(db, invoice_id=invoice_id, dry_run=dry_run).as_dict()
    raise ValueError(f"unsupported_action:{action}")


def _bb_invoice_worker(run_id: UUID) -> None:
    db = SessionLocal()
    try:
        run = db.get(BbInvoiceSyncRun, run_id)
        if not run:
            return
        filters = run.filters_json or {}
        invoices = _invoice_ids_for_filters(db, filters)
        run.total_seen = len(invoices)
        db.commit()

        top = int(filters.get("top") or 50)
        start_idx = int(run.cursor_index or 0)
        for idx in range(start_idx, min(len(invoices), top)):
            db.refresh(run)
            if run.status in {"paused", "cancelled"}:
                run.cursor_index = idx
                db.commit()
                return
            inv = invoices[idx]
            try:
                envelope = _execute_invoice_action(
                    db,
                    invoice_id=inv.id,
                    action=run.action,
                    dry_run=bool(run.dry_run),
                )
                ok = bool(envelope.get("ok"))
                summary = (envelope.get("derived") or {}).get("summary_de") or envelope.get("error", {}).get("message")
                item = BbInvoiceSyncRunItem(
                    run_id=run.id,
                    invoice_id=inv.id,
                    invoice_nr=inv.invoice_nr,
                    ok=ok,
                    summary=summary,
                    envelope_json=envelope,
                )
                db.add(item)
                run.total_processed += 1
                if ok:
                    run.total_ok += 1
                else:
                    run.total_failed += 1
                db.commit()
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                run = db.get(BbInvoiceSyncRun, run_id)
                if not run:
                    return
                item = BbInvoiceSyncRunItem(
                    run_id=run.id,
                    invoice_id=inv.id,
                    invoice_nr=inv.invoice_nr,
                    ok=False,
                    summary=str(exc),
                    envelope_json={"ok": False, "error": {"message": str(exc)}},
                )
                db.add(item)
                run.total_processed += 1
                run.total_failed += 1
                run.last_error = str(exc)
                db.commit()
            run.cursor_index = idx + 1
            time.sleep(0.08)

        run = db.get(BbInvoiceSyncRun, run_id)
        if run and run.status == "running":
            run.status = "done"
            run.finished_at = datetime.now(UTC)
            db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        run = db.get(BbInvoiceSyncRun, run_id)
        if run:
            run.status = "error"
            run.last_error = str(exc)
            run.finished_at = datetime.now(UTC)
            db.commit()
    finally:
        db.close()


def spawn_bb_invoice_worker(run_id: UUID) -> None:
    thread = threading.Thread(
        target=_bb_invoice_worker,
        args=(run_id,),
        daemon=True,
        name=f"bb-invoice-run-{run_id}",
    )
    thread.start()


def start_bb_invoice_sync_run(
    db: Session,
    *,
    action: str,
    dry_run: bool = True,
    filters: dict | None = None,
) -> dict:
    running = db.execute(
        select(BbInvoiceSyncRun).where(
            BbInvoiceSyncRun.deleted_at.is_(None),
            BbInvoiceSyncRun.status == "running",
        )
    ).scalar_one_or_none()
    if running:
        raise LookupError("bb_invoice_run_already_active")

    run = BbInvoiceSyncRun(
        status="running",
        action=action,
        dry_run=bool(dry_run),
        filters_json=filters or {},
        started_at=datetime.now(UTC),
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    spawn_bb_invoice_worker(run.id)
    return {"run_id": str(run.id), "status": run.status, "action": run.action}


def get_bb_invoice_sync_live_log(db: Session, *, run_id: UUID) -> dict:
    run = db.get(BbInvoiceSyncRun, run_id)
    if not run:
        raise LookupError("run_not_found")
    items = db.execute(
        select(BbInvoiceSyncRunItem)
        .where(BbInvoiceSyncRunItem.run_id == run_id, BbInvoiceSyncRunItem.deleted_at.is_(None))
        .order_by(BbInvoiceSyncRunItem.created_at.asc())
    ).scalars().all()
    return {
        "run_id": str(run.id),
        "status": run.status,
        "action": run.action,
        "dry_run": run.dry_run,
        "total_seen": run.total_seen,
        "total_processed": run.total_processed,
        "total_ok": run.total_ok,
        "total_failed": run.total_failed,
        "items": [
            {
                "id": str(item.id),
                "invoice_id": str(item.invoice_id),
                "invoice_nr": item.invoice_nr,
                "ok": item.ok,
                "summary": item.summary,
                "envelope": item.envelope_json,
            }
            for item in items
        ],
    }


def pause_bb_invoice_sync_run(db: Session, *, run_id: UUID) -> dict:
    run = db.get(BbInvoiceSyncRun, run_id)
    if not run:
        raise LookupError("run_not_found")
    if run.status == "running":
        run.status = "paused"
        db.commit()
    return {"run_id": str(run.id), "status": run.status}


def resume_bb_invoice_sync_run(db: Session, *, run_id: UUID) -> dict:
    run = db.get(BbInvoiceSyncRun, run_id)
    if not run:
        raise LookupError("run_not_found")
    if run.status == "paused":
        run.status = "running"
        db.commit()
        spawn_bb_invoice_worker(run.id)
    return {"run_id": str(run.id), "status": run.status}


def cancel_bb_invoice_sync_run(db: Session, *, run_id: UUID) -> dict:
    run = db.get(BbInvoiceSyncRun, run_id)
    if not run:
        raise LookupError("run_not_found")
    run.status = "cancelled"
    run.finished_at = datetime.now(UTC)
    db.commit()
    return {"run_id": str(run.id), "status": run.status}
