#!/usr/bin/env python3
"""Smoke tests for BB / Finanzen payments importer gates (G0–G14)."""
from __future__ import annotations

import sys
import time
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.finanzen.bb_invoices.service import (
    cancel_bb_invoice_sync_run,
    get_bb_invoice_sync_live_log,
    start_bb_invoice_sync_run,
)
from app.finanzen.payments.service import (
    cancel_payment_run,
    commit_payment_batch,
    get_payment_bb_status,
    get_payment_classification_bundle,
    get_payment_queue_stats,
    get_payment_run_live_log,
    get_payment_run_progress,
    list_payment_stage_items,
    reclassify_payment_stage_item,
    requeue_staged_payments,
    start_payment_import_run,
)
from app.models.finanzen import BbInvoiceSyncRun, PaymentToClassify, PaymentsCsvReference, PaymentsStageItem, PaymentsStageRun
from app.finanzen.payments.csv_profiles import normalize_iban
from app.finanzen.payments.sync_bb import sync_payments_from_bb
from app.models.finanzen import PaymentsCsvReference
from app.services.buchhaltungsbutler_sync.actions import list_sync_invoices, preflight
from app.services.matchers.payment_bool import _load_payment_entity_buzzword_rows
from app.services.payment_stage_matching_contract import read_abgleich


def _log_item_count(last) -> int:
    if last is None:
        return 0
    if isinstance(last, dict):
        return len(last.get("items") or [])
    items = getattr(last, "items", None)
    return len(items) if isinstance(items, list) else 0


def _log_status(last) -> str | None:
    if last is None:
        return None
    if isinstance(last, dict):
        return last.get("status")
    return getattr(last, "status", None)


def _wait_for_run(db, *, get_log, run_id: UUID, timeout_s: float = 30.0, min_items: int = 0):
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        last = get_log(db, run_id=run_id)
        status = _log_status(last)
        item_count = _log_item_count(last)
        if status in {"done", "paused", "cancelled", "error"} and item_count >= min_items:
            return last
        if status in {"done", "paused", "cancelled", "error"} and min_items == 0:
            return last
        time.sleep(0.25)
    return last


def main() -> int:
    errors: list[str] = []
    db = SessionLocal()
    try:
        pf = preflight(db)
        print("G-preflight:", pf)

        invoices = list_sync_invoices(db, limit=5)
        print("G-invoices_list:", len(invoices))

        stats = get_payment_queue_stats(db)
        print("G-queue_stats_before:", stats.pending, "pending", len(stats.preview), "preview")
        if stats.pending < 0:
            errors.append("G0:invalid_pending_count")

        sync = sync_payments_from_bb(db, dry_run=True, full_backfill=False)
        print("G-sync_bb_dry:", sync)
        if "seen" not in sync:
            errors.append("G5:sync_bb_missing_seen")
        if "already_in_db" not in sync:
            errors.append("G5:sync_bb_missing_already_in_db")
        if "interpretation" not in sync:
            errors.append("G5:sync_bb_missing_interpretation")

        bb_status = get_payment_bb_status(db)
        print("G5:bb_status:", bb_status.bb_reachable, "queue_total:", bb_status.queue_total)
        if bb_status.queue_total < 0:
            errors.append("G5:invalid_queue_total")

        stats_after = get_payment_queue_stats(db)
        print("G-queue_stats_after_dry:", stats_after.pending, "pending", stats_after.staged, "staged")

        buzzword_rows = _load_payment_entity_buzzword_rows(db)
        print("G7:buzzword_rows:", len(buzzword_rows))
        if len(buzzword_rows) == 0:
            errors.append("G7:no_payment_entity_buzzwords")

        if stats_after.pending == 0:
            try:
                start_payment_import_run(db, top=5)
                errors.append("G3:run_should_fail_on_empty_queue")
            except LookupError as exc:
                if str(exc) != "queue_empty":
                    errors.append(f"G3:run_start:{exc}")
                else:
                    print("G3: queue_empty OK")

        if stats_after.pending == 0 and stats_after.staged > 0:
            rq = requeue_staged_payments(db, limit=5)
            print("G-requeue_staged:", rq)
            stats_after = get_payment_queue_stats(db)

        running = db.execute(
            select(PaymentsStageRun).where(PaymentsStageRun.status == "running", PaymentsStageRun.deleted_at.is_(None))
        ).scalar_one_or_none()
        if running:
            cancel_payment_run(db, run_id=running.id)
            print("G-cancelled_stale_run:", running.id)

        if stats_after.pending > 0:
            run = start_payment_import_run(db, top=min(5, stats_after.pending))
            run_id = UUID(run["run_id"])
            print("G3:run_start:", run)
            if run.get("pending_before_run", 0) <= 0:
                errors.append("G3:pending_before_run_zero")
            log = _wait_for_run(db, get_log=get_payment_run_live_log, run_id=run_id, min_items=1, timeout_s=45.0)
            print("G3:live_log:", _log_status(log), _log_item_count(log), "last_error:", getattr(log, "last_error", None))
            if _log_item_count(log) < 1:
                errors.append("G3:no_live_log_items_in_45s")
            prog = get_payment_run_progress(db, run_id=run_id)
            print("G4:progress:", prog.status, prog.cursor_index, prog.total_inserted)
            if getattr(log, "currently_processing_queue_id", None) is None and log.status == "running":
                print("G4:currently_processing_queue_id: optional during idle cursor")
            if log.status not in {"running", "done", "paused", "cancelled", "error"}:
                errors.append(f"G3:unexpected_run_status:{log.status}")

            backlog = list_payment_stage_items(db, run_id=run_id, limit=150)
            print("G0:stage_items_list:", backlog.total)
            first_item = backlog.items[0]

            bundle = get_payment_classification_bundle(db, item_id=first_item.id)
            print("G-DTO1:bundle_keys:", sorted(bundle.keys()))
            for key in ("abgleich", "entscheidung", "ziel"):
                if key not in bundle:
                    errors.append(f"G-DTO1:missing_{key}")
            abgleich = bundle.get("abgleich") or {}
            if not isinstance(abgleich.get("entity_candidates"), list):
                errors.append("G-DTO1:missing_entity_candidates")

            fp_before = read_abgleich(db.get(PaymentsStageItem, first_item.id)).get("text_fingerprint")
            reclassified = reclassify_payment_stage_item(db, item_id=first_item.id)
            print("G8:reclassify:", reclassified.matching_status, len(reclassified.match_candidates or []))
            item_row = db.get(PaymentsStageItem, first_item.id)
            fp_after = read_abgleich(item_row).get("text_fingerprint")
            if fp_hash := fp_before:
                if fp_after and fp_hash != fp_after:
                    errors.append("G-DTO2:abgleich_fingerprint_changed_without_text_change")

            sources = {c.source for c in (reclassified.match_candidates or [])}
            if sources == {"name_fuzzy"}:
                errors.append("G7:fuzzy_only_match")

            reclassify_payment_stage_item(db, item_id=first_item.id)
            commit = commit_payment_batch(db, run_id=run_id, item_ids=[])
            print("G10:commit:", commit)
            if "committed" not in commit:
                errors.append("G10:commit_missing_committed")
            if commit.get("item_results") is None:
                errors.append("G10:commit_missing_item_results")
            if commit.get("commit_enabled") is not True:
                errors.append("G10:commit_enabled_should_default_true")

        bb_running = db.execute(
            select(BbInvoiceSyncRun).where(BbInvoiceSyncRun.status == "running", BbInvoiceSyncRun.deleted_at.is_(None))
        ).scalar_one_or_none()
        if bb_running:
            cancel_bb_invoice_sync_run(db, run_id=bb_running.id)

        bb_run = start_bb_invoice_sync_run(
            db,
            action="check_present",
            dry_run=True,
            filters={"classification_status": "finalized", "invoice_correct": True, "limit": 5, "top": 2},
        )
        bb_run_id = UUID(bb_run["run_id"])
        bb_log = _wait_for_run(db, get_log=get_bb_invoice_sync_live_log, run_id=bb_run_id)
        print("G13:bb_invoice_live_log:", bb_log.get("status"), len(bb_log.get("items") or []))

        csv_ref_total = db.execute(select(func.count()).select_from(PaymentsCsvReference)).scalar_one()
        queue_rows = db.execute(select(PaymentToClassify)).scalars().all()
        queue_iban = sum(1 for r in queue_rows if normalize_iban(r.counterparty_iban))
        print("G14:csv_reference_rows:", csv_ref_total)
        print("G14:queue_iban:", queue_iban, "/", len(queue_rows))
        if csv_ref_total > 0:
            enriched_count = db.execute(
                select(func.count()).select_from(PaymentsCsvReference).where(
                    PaymentsCsvReference.enriched_at.is_not(None)
                )
            ).scalar_one()
            print("G14:csv_enriched:", enriched_count)
            if enriched_count == 0:
                errors.append("G14:no_csv_enrichment_after_import")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"G13:exception:{exc}")
        import traceback

        traceback.print_exc()
    finally:
        db.close()

    if errors:
        print("FAIL:", errors)
        return 1
    print("OK: bb_finanzen_smoke G0–G14 passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
