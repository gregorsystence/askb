"""Finanzen module: payments, finanzamt, abrechnungslaeufe entry point."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.finanzen.bb_invoices.service import (
    cancel_bb_invoice_sync_run,
    get_bb_invoice_sync_live_log,
    pause_bb_invoice_sync_run,
    resume_bb_invoice_sync_run,
    start_bb_invoice_sync_run,
)
from app.finanzen.finanzamt.service import (
    create_case,
    create_contact,
    create_document,
    create_office,
    delete_contact,
    delete_office,
    list_cases,
    list_contacts,
    list_documents,
    list_offices,
    update_case,
    update_contact,
    update_office,
)
from app.finanzen.payments.service import (
    cancel_payment_run,
    cancel_running_payment_runs,
    commit_payment_batch,
    get_payment_bb_status,
    get_payment_classification_bundle,
    get_payment_queue_errors,
    get_payment_queue_stats,
    get_payment_run,
    get_payment_run_live_log,
    get_payment_run_progress,
    get_payment_reconnect_candidate,
    get_csv_candidates_for_queue_id,
    link_csv_reference_to_queue,
    rematch_csv_references,
    list_committed_payments,
    delete_committed_payment,
    list_active_payment_runs,
    list_payment_stage_items,
    pause_payment_run,
    reclassify_payment_batch,
    reclassify_payment_run,
    reclassify_payment_stage_item,
    requeue_staged_payments,
    resume_payment_run,
    start_payment_import_run,
    update_payment_stage_item,
)
from app.finanzen.payments.sync_bb import sync_payments_from_bb


def run_finanzen_action(action: str, ctx: dict[str, Any], db: Session) -> Any:
    """Single entry for finanzen submodule dispatch."""
    if action == "payments.sync_bb":
        result = sync_payments_from_bb(
            db,
            dry_run=bool(ctx.get("dry_run")),
            date_from=ctx.get("date_from"),
            full_backfill=bool(ctx.get("full_backfill")),
        )
        return result
    if action == "payments.bb_status":
        return get_payment_bb_status(db)
    if action == "payments.queue_stats":
        return get_payment_queue_stats(
            db,
            mandant_id=ctx.get("mandant_id"),
            date_from=ctx.get("date_from"),
            date_to=ctx.get("date_to"),
            direction=ctx.get("direction"),
            preview_limit=int(ctx.get("preview_limit") or 25),
        )
    if action == "payments.queue_errors":
        return get_payment_queue_errors(db, limit=int(ctx.get("limit") or 20))
    if action == "payments.run_progress":
        return get_payment_run_progress(db, run_id=ctx["run_id"])
    if action == "payments.get_run":
        return get_payment_run(db, run_id=ctx["run_id"])
    if action == "payments.classification_bundle":
        return get_payment_classification_bundle(db, item_id=ctx["item_id"])
    if action == "payments.requeue_staged":
        return requeue_staged_payments(db, limit=int(ctx.get("limit") or 500))
    if action == "payments.csv_candidates":
        return get_csv_candidates_for_queue_id(db, queue_id=ctx["queue_id"])
    if action == "payments.link_csv":
        return link_csv_reference_to_queue(
            db,
            reference_id=ctx["reference_id"],
            queue_id=ctx["queue_id"],
        )
    if action == "payments.rematch_csv":
        return rematch_csv_references(db)
    if action == "payments.start_run":
        return start_payment_import_run(
            db,
            mandant_id=ctx.get("mandant_id"),
            date_from=ctx.get("date_from"),
            date_to=ctx.get("date_to"),
            direction=ctx.get("direction"),
            top=int(ctx.get("top") or 150),
        )
    if action == "payments.list_stage_items":
        return list_payment_stage_items(db, run_id=ctx.get("run_id"), limit=int(ctx.get("limit") or 150))
    if action == "payments.live_log":
        return get_payment_run_live_log(db, run_id=ctx["run_id"], limit=int(ctx.get("limit") or 150))
    if action == "payments.pause_run":
        return pause_payment_run(db, run_id=ctx["run_id"])
    if action == "payments.resume_run":
        return resume_payment_run(db, run_id=ctx["run_id"])
    if action == "payments.cancel_run":
        return cancel_payment_run(db, run_id=ctx["run_id"])
    if action == "payments.list_active_runs":
        return list_active_payment_runs(db)
    if action == "payments.reconnect_candidate":
        return get_payment_reconnect_candidate(db)
    if action == "payments.cancel_running_runs":
        return cancel_running_payment_runs(db)
    if action == "payments.update_stage_item":
        payload = ctx.get("payload") or {}
        return update_payment_stage_item(db, item_id=ctx["item_id"], payload=payload)
    if action == "payments.reclassify_stage_item":
        return reclassify_payment_stage_item(db, item_id=ctx["item_id"])
    if action == "payments.reclassify_batch":
        return reclassify_payment_batch(db, item_ids=ctx.get("item_ids") or [])
    if action == "payments.reclassify_run":
        return reclassify_payment_run(db, run_id=ctx["run_id"])
    if action == "payments.commit_batch":
        return commit_payment_batch(
            db,
            run_id=ctx["run_id"],
            item_ids=ctx.get("item_ids") or [],
            dry_run=bool(ctx.get("dry_run")),
        )
    if action == "payments.list":
        return list_committed_payments(db, filters=ctx)
    if action == "payments.delete_committed":
        return delete_committed_payment(db, payment_id=ctx["payment_id"])
    if action == "bb_invoices.start_run":
        return start_bb_invoice_sync_run(
            db,
            action=str(ctx["action"]),
            dry_run=bool(ctx.get("dry_run", True)),
            filters=ctx.get("filters") or {},
        )
    if action == "bb_invoices.live_log":
        return get_bb_invoice_sync_live_log(db, run_id=ctx["run_id"])
    if action == "bb_invoices.pause_run":
        return pause_bb_invoice_sync_run(db, run_id=ctx["run_id"])
    if action == "bb_invoices.resume_run":
        return resume_bb_invoice_sync_run(db, run_id=ctx["run_id"])
    if action == "bb_invoices.cancel_run":
        return cancel_bb_invoice_sync_run(db, run_id=ctx["run_id"])
    if action == "finanzamt.list_offices":
        return list_offices(db, mandant_id=ctx.get("mandant_id"), q=ctx.get("q"), sort=ctx.get("sort") or "name_asc")
    if action == "finanzamt.create_office":
        return create_office(db, payload=ctx["payload"])
    if action == "finanzamt.update_office":
        return update_office(db, office_id=ctx["office_id"], payload=ctx["payload"])
    if action == "finanzamt.delete_office":
        return delete_office(db, office_id=ctx["office_id"])
    if action == "finanzamt.list_contacts":
        return list_contacts(
            db,
            finanzamt_id=ctx.get("finanzamt_id"),
            mandant_id=ctx.get("mandant_id"),
            q=ctx.get("q"),
        )
    if action == "finanzamt.create_contact":
        return create_contact(db, payload=ctx["payload"])
    if action == "finanzamt.update_contact":
        return update_contact(db, contact_id=ctx["contact_id"], payload=ctx["payload"])
    if action == "finanzamt.delete_contact":
        return delete_contact(db, contact_id=ctx["contact_id"])
    if action == "finanzamt.list_documents":
        return list_documents(db, mandant_id=ctx.get("mandant_id"))
    if action == "finanzamt.create_document":
        return create_document(db, payload=ctx["payload"])
    if action == "finanzamt.list_cases":
        return list_cases(db, mandant_id=ctx.get("mandant_id"))
    if action == "finanzamt.create_case":
        return create_case(db, payload=ctx["payload"])
    if action == "finanzamt.update_case":
        return update_case(db, case_id=ctx["case_id"], payload=ctx["payload"])
    if action == "abrechnungslaeufe.list":
        return {"items": [], "total": 0, "phase": "stub"}
    raise ValueError(f"Unknown finanzen action: {action}")
