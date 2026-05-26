"""Payments stage orchestration and list/commit."""
from __future__ import annotations

import threading
import time
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.models.banking_account import BankingAccount
from app.models.contractor import Contractor
from app.models.customer import Customer
from app.models.finanzen import (
    AccountPayment,
    PaymentToClassify,
    PaymentsImportState,
    PaymentsStageItem,
    PaymentsStageRun,
)
from app.models.mandant import Mandant
from app.models.supplier import Supplier
from app.schemas.finanzen.payments import (
    PaymentListItemRead,
    PaymentMatchCandidateRead,
    PaymentQueueErrorItem,
    PaymentQueuePreviewItem,
    PaymentQueueStatsResponse,
    PaymentRunLiveLogRead,
    PaymentRunProgressRead,
    PaymentRunProgressRow,
    PaymentRunRead,
    PaymentStageItemRead,
    PaymentStageItemsListResponse,
)
from app.services.matchers.payment_bool import PAYMENTS_COMMIT_ENABLED
from app.services.payment_stage_dto_adapter import build_payment_classification_bundle
from app.services.payment_stage_matching_contract import (
    build_payment_matching_preview,
    compose_matching_reasons_for_api,
    read_entscheidung,
    write_entscheidung,
)
from app.services.payments_stage import classify_queue_row, commit_payment_classification, reclassify_stage_item
from app.finanzen.payments.csv_reference_match import (
    csv_cross_reference_stats,
    csv_reference_to_summary,
    find_csv_candidates_for_queue,
    get_linked_csv_reference,
    manual_link_csv_to_queue,
    rematch_unmatched_csv_references,
)

SOURCE = "buchhaltungsbutler"


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    return date.fromisoformat(str(value)[:10])


def _filters_dict(
    *,
    mandant_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    direction: str | None = None,
) -> dict:
    return {
        "mandant_id": str(mandant_id) if mandant_id else None,
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
        "direction": direction or "all",
    }


def _queue_query(db: Session, filters: dict):
    stmt = select(PaymentToClassify).where(PaymentToClassify.status == "pending")
    if filters.get("mandant_id"):
        stmt = stmt.where(PaymentToClassify.mandant_id == UUID(str(filters["mandant_id"])))
    if filters.get("date_from"):
        stmt = stmt.where(PaymentToClassify.booking_date >= _parse_date(filters["date_from"]))
    if filters.get("date_to"):
        stmt = stmt.where(PaymentToClassify.booking_date <= _parse_date(filters["date_to"]))
    direction = filters.get("direction")
    if direction and direction != "all":
        stmt = stmt.where(PaymentToClassify.direction == direction)
    return stmt.order_by(PaymentToClassify.booking_date.asc().nullslast(), PaymentToClassify.created_at.asc())


def _queue_row_to_progress(row: PaymentToClassify | None) -> PaymentRunProgressRow | None:
    if not row:
        return None
    return PaymentRunProgressRow(
        queue_id=row.id,
        bb_external_id=row.bb_external_id,
        booking_date=row.booking_date,
        amount=row.amount,
        counterparty_name=row.counterparty_name,
        counterparty_iban=row.counterparty_iban,
        purpose=row.purpose,
    )


def _entity_label(db: Session, entity_kind: str | None, entity_id: UUID | None) -> str | None:
    if not entity_kind or not entity_id:
        return None
    if entity_kind == "kunde":
        row = db.get(Customer, entity_id)
        return row.company_name if row else None
    if entity_kind == "lieferant":
        row = db.get(Supplier, entity_id)
        return (row.company or row.name) if row else None
    if entity_kind == "subunternehmer":
        row = db.get(Contractor, entity_id)
        return (row.contractor_company or row.contractor_name) if row else None
    if entity_kind == "mandant":
        row = db.get(Mandant, entity_id)
        return row.company_name if row else None
    return None


def _owner_kind_matches(entity_kind: str | None, owner_kind: str | None) -> bool:
    if not entity_kind or not owner_kind:
        return False
    kind_map = {
        "kunde": {"kunde", "customer"},
        "lieferant": {"lieferant", "supplier"},
        "subunternehmer": {"subunternehmer", "contractor"},
        "mandant": {"mandant"},
    }
    allowed = kind_map.get(entity_kind, set())
    return str(owner_kind).lower() in allowed


def _validate_bank_owner(db: Session, *, bank_account_id: UUID, entity_kind: str | None, entity_id: UUID | None) -> None:
    bank = db.get(BankingAccount, bank_account_id)
    if not bank or bank.deleted_at is not None:
        raise ValueError("bank_not_found")
    if not entity_kind or not entity_id:
        raise ValueError("entity_required_for_bank")
    if not _owner_kind_matches(entity_kind, bank.owner_kind) or bank.owner_id != entity_id:
        raise ValueError("bank_owner_mismatch")


def _match_candidates_from_item(item: PaymentsStageItem) -> list[PaymentMatchCandidateRead]:
    reasons = item.matching_reasons or {}
    entscheidung = reasons.get("entscheidung") if isinstance(reasons, dict) else {}
    raw = None
    if isinstance(entscheidung, dict):
        raw = entscheidung.get("match_candidates")
    if raw is None and isinstance(reasons, dict):
        raw = reasons.get("match_candidates")
    if not isinstance(raw, list):
        return []
    out: list[PaymentMatchCandidateRead] = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        try:
            out.append(PaymentMatchCandidateRead.model_validate(row))
        except Exception:  # noqa: BLE001
            continue
    return out


def _entscheidung_dict(item: PaymentsStageItem) -> dict:
    return read_entscheidung(item)


def _stage_item_to_read(db: Session, item: PaymentsStageItem, *, queue_error: str | None = None) -> PaymentStageItemRead:
    signals = item.field_signals or {}
    entscheidung = _entscheidung_dict(item)
    entity_match = signals.get("entity_match")
    match_score = entscheidung.get("match_score")
    if match_score is None and isinstance(entity_match, dict):
        match_score = entity_match.get("score")
    if match_score is None and item.matching_status == "matched":
        match_score = 1.0
    if match_score is None:
        candidates = _match_candidates_from_item(item)
        if candidates:
            match_score = candidates[0].score
    bank_status = "linked" if item.bank_account_id else ("suggested" if item.suggested_bank_account else "missing")
    match_source = entscheidung.get("match_source")
    if not match_source and isinstance(item.matching_reasons, dict):
        match_source = item.matching_reasons.get("match_source")
    review_complete = bool(item.entity_kind and item.entity_id and item.bank_account_id)
    payment_preview = build_payment_matching_preview(item)
    csv_ref = get_linked_csv_reference(db, queue_id=item.queue_id, bb_payload=item.bb_payload)
    csv_summary = csv_reference_to_summary(csv_ref) if csv_ref else None
    csv_candidates: list[dict] = []
    if not csv_summary and item.queue_id:
        queue_row = db.get(PaymentToClassify, item.queue_id)
        if queue_row:
            csv_candidates = find_csv_candidates_for_queue(db, queue_row, limit=5)
    data = PaymentStageItemRead.model_validate(item)
    return data.model_copy(
        update={
            "entity_label": _entity_label(db, item.entity_kind, item.entity_id),
            "match_score": float(match_score) if match_score is not None else payment_preview.get("match_score"),
            "bank_account_status": bank_status,
            "last_error": queue_error,
            "match_candidates": _match_candidates_from_item(item),
            "match_source": match_source,
            "review_complete": review_complete,
            "matching_reasons": compose_matching_reasons_for_api(item),
            "payment_matching_preview": payment_preview,
            "csv_reference": csv_summary,
            "csv_match_status": csv_summary.get("match_status") if csv_summary else ("missing" if csv_candidates else "none"),
            "csv_candidates": csv_candidates,
        }
    )


def requeue_staged_payments(db: Session, *, limit: int = 500) -> dict:
    rows = db.execute(
        select(PaymentToClassify)
        .where(PaymentToClassify.status == "staged")
        .order_by(PaymentToClassify.booking_date.asc().nullslast())
        .limit(max(1, min(int(limit), 5000)))
    ).scalars().all()
    count = 0
    for row in rows:
        row.status = "pending"
        row.stage_item_id = None
        row.last_error = None
        count += 1
    db.commit()
    return {"requeued": count}


def get_payment_queue_stats(
    db: Session,
    *,
    mandant_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    direction: str | None = None,
    preview_limit: int = 25,
) -> PaymentQueueStatsResponse:
    filters = _filters_dict(mandant_id=mandant_id, date_from=date_from, date_to=date_to, direction=direction)

    def _count(status: str) -> int:
        stmt = select(func.count()).select_from(PaymentToClassify).where(PaymentToClassify.status == status)
        if filters.get("mandant_id"):
            stmt = stmt.where(PaymentToClassify.mandant_id == UUID(str(filters["mandant_id"])))
        if filters.get("date_from"):
            stmt = stmt.where(PaymentToClassify.booking_date >= _parse_date(filters["date_from"]))
        if filters.get("date_to"):
            stmt = stmt.where(PaymentToClassify.booking_date <= _parse_date(filters["date_to"]))
        if filters.get("direction") and filters["direction"] != "all":
            stmt = stmt.where(PaymentToClassify.direction == filters["direction"])
        return int(db.execute(stmt).scalar_one())

    preview_rows = db.execute(_queue_query(db, filters).limit(preview_limit)).scalars().all()
    state = db.execute(
        select(PaymentsImportState).where(PaymentsImportState.source == SOURCE)
    ).scalar_one_or_none()
    csv_stats = csv_cross_reference_stats(db)

    return PaymentQueueStatsResponse(
        pending=_count("pending"),
        staged=_count("staged"),
        committed=_count("committed"),
        error=_count("error"),
        preview=[PaymentQueuePreviewItem.model_validate(r) for r in preview_rows],
        last_sync_error=state.last_error if state else None,
        last_synced_at=state.last_synced_at if state else None,
        commit_enabled=PAYMENTS_COMMIT_ENABLED,
        csv_total=csv_stats["csv_total"],
        csv_matched_bb=csv_stats["csv_matched_bb"],
        csv_unmatched=csv_stats["csv_unmatched"],
        csv_conflict=csv_stats["csv_conflict"],
        bb_with_csv_match=csv_stats["bb_with_csv_match"],
        bb_without_csv_match=csv_stats["bb_without_csv_match"],
    )


def get_payment_queue_errors(db: Session, *, limit: int = 20) -> list[PaymentQueueErrorItem]:
    rows = db.execute(
        select(PaymentToClassify)
        .where(PaymentToClassify.status == "error")
        .order_by(PaymentToClassify.updated_at.desc().nullslast(), PaymentToClassify.created_at.desc())
        .limit(max(1, min(int(limit), 100)))
    ).scalars().all()
    return [PaymentQueueErrorItem.model_validate(r) for r in rows]


def _run_payment_worker(run_id: UUID) -> None:
    db = SessionLocal()
    try:
        run = db.get(PaymentsStageRun, run_id)
        if not run:
            return
        filters = run.filters_json or {}
        mandant_id = UUID(str(filters["mandant_id"])) if filters.get("mandant_id") else None
        top = int(filters.get("top") or 150)
        pending = db.execute(_queue_query(db, filters)).scalars().all()
        run.total_seen = len(pending)
        db.commit()

        start_idx = int(run.cursor_index or 0)
        for idx in range(start_idx, min(len(pending), top)):
            db.refresh(run)
            if run.status in {"paused", "cancelled"}:
                run.cursor_index = idx
                db.commit()
                return
            row = pending[idx]
            try:
                item = classify_queue_row(db, run=run, queue_row=row, mandant_id=mandant_id)
                if item:
                    row.status = "staged"
                    row.stage_item_id = item.id
                    run.total_inserted += 1
                db.commit()
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                run = db.get(PaymentsStageRun, run_id)
                if not run:
                    return
                run.total_failed += 1
                run.last_error = str(exc)
                row = db.get(PaymentToClassify, row.id)
                if row:
                    row.last_error = str(exc)
                    row.status = "error"
                db.commit()
            run = db.get(PaymentsStageRun, run_id)
            if run:
                run.cursor_index = idx + 1
                db.commit()
            time.sleep(0.05)

        run = db.get(PaymentsStageRun, run_id)
        if run and run.status == "running":
            run.status = "done"
            run.finished_at = datetime.now(UTC)
            db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        run = db.get(PaymentsStageRun, run_id)
        if run:
            run.status = "error"
            run.last_error = str(exc)
            run.finished_at = datetime.now(UTC)
            db.commit()
    finally:
        db.close()


def spawn_payment_run_worker(run_id: UUID) -> None:
    thread = threading.Thread(
        target=_run_payment_worker,
        args=(run_id,),
        daemon=True,
        name=f"payments-run-{run_id}",
    )
    thread.start()


def start_payment_import_run(
    db: Session,
    *,
    mandant_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    direction: str | None = None,
    top: int = 150,
) -> dict:
    running = db.execute(
        select(PaymentsStageRun).where(
            PaymentsStageRun.deleted_at.is_(None),
            PaymentsStageRun.status == "running",
        )
    ).scalar_one_or_none()
    if running:
        raise LookupError("payment_run_already_active")

    filters = _filters_dict(mandant_id=mandant_id, date_from=date_from, date_to=date_to, direction=direction)
    filters["top"] = max(1, min(int(top), 150))

    pending_count = db.execute(
        select(func.count()).select_from(_queue_query(db, filters).subquery())
    ).scalar_one()
    if pending_count == 0:
        raise LookupError("queue_empty")

    run = PaymentsStageRun(
        status="running",
        mode="delta",
        filters_json=filters,
        cursor_index=0,
        started_at=datetime.now(UTC),
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    spawn_payment_run_worker(run.id)
    return {
        "run_id": str(run.id),
        "total_seen": 0,
        "total_inserted": 0,
        "pending_before_run": int(pending_count),
        "queue_empty": False,
    }


def get_payment_run_progress(db: Session, *, run_id: UUID) -> PaymentRunProgressRead:
    run = db.get(PaymentsStageRun, run_id)
    if not run:
        raise LookupError("run_not_found")
    filters = run.filters_json or {}
    pending = db.execute(_queue_query(db, filters)).scalars().all()
    cursor = int(run.cursor_index or 0)
    current = pending[cursor] if run.status == "running" and cursor < len(pending) else None
    next_rows = [_queue_row_to_progress(r) for r in pending[cursor : cursor + 5] if _queue_row_to_progress(r)]
    return PaymentRunProgressRead(
        run_id=run.id,
        status=run.status,
        cursor_index=cursor,
        total_seen=run.total_seen,
        total_inserted=run.total_inserted,
        total_failed=run.total_failed,
        last_error=run.last_error,
        current_row=_queue_row_to_progress(current),
        next_rows=[r for r in next_rows if r],
    )


def pause_payment_run(db: Session, *, run_id: UUID) -> dict:
    run = db.get(PaymentsStageRun, run_id)
    if not run:
        raise LookupError("run_not_found")
    if run.status == "running":
        run.status = "paused"
        db.commit()
    return {"run_id": str(run.id), "status": run.status}


def resume_payment_run(db: Session, *, run_id: UUID) -> dict:
    run = db.get(PaymentsStageRun, run_id)
    if not run:
        raise LookupError("run_not_found")
    if run.status == "paused":
        run.status = "running"
        db.commit()
        spawn_payment_run_worker(run.id)
    return {"run_id": str(run.id), "status": run.status}


def cancel_payment_run(db: Session, *, run_id: UUID) -> dict:
    run = db.get(PaymentsStageRun, run_id)
    if not run:
        raise LookupError("run_not_found")
    run.status = "cancelled"
    run.finished_at = datetime.now(UTC)
    db.commit()
    return {"run_id": str(run.id), "status": run.status}


def list_active_payment_runs(db: Session) -> dict:
    rows = db.execute(
        select(PaymentsStageRun)
        .where(
            PaymentsStageRun.deleted_at.is_(None),
            PaymentsStageRun.status.in_(["running", "paused"]),
        )
        .order_by(PaymentsStageRun.started_at.desc())
    ).scalars().all()
    return {
        "runs": [
            {
                "run_id": str(row.id),
                "status": row.status,
                "started_at": row.started_at.isoformat() if row.started_at else None,
                "total_seen": int(row.total_seen or 0),
                "total_inserted": int(row.total_inserted or 0),
            }
            for row in rows
        ],
        "count": len(rows),
    }


def cancel_running_payment_runs(db: Session) -> dict:
    rows = db.execute(
        select(PaymentsStageRun).where(
            PaymentsStageRun.deleted_at.is_(None),
            PaymentsStageRun.status.in_(["running", "paused"]),
        )
    ).scalars().all()
    now = datetime.now(UTC)
    for row in rows:
        row.status = "cancelled"
        row.finished_at = now
    db.commit()
    return {"cancelled": len(rows), "running_before": len(rows)}


def list_payment_stage_items(db: Session, *, run_id: UUID | None = None, limit: int = 150) -> PaymentStageItemsListResponse:
    cap = max(1, min(int(limit), 150))
    stmt = select(PaymentsStageItem).where(PaymentsStageItem.deleted_at.is_(None))
    if run_id:
        stmt = stmt.where(PaymentsStageItem.run_id == run_id)
    stmt = stmt.order_by(PaymentsStageItem.created_at.asc()).limit(cap)
    rows = db.execute(stmt).scalars().all()
    items = [_stage_item_to_read(db, row) for row in rows]
    return PaymentStageItemsListResponse(run_id=run_id, items=items, total=len(items))


def get_payment_run_live_log(db: Session, *, run_id: UUID, limit: int = 150) -> PaymentRunLiveLogRead:
    run = db.get(PaymentsStageRun, run_id)
    if not run:
        raise LookupError("run_not_found")
    items = db.execute(
        select(PaymentsStageItem)
        .where(PaymentsStageItem.run_id == run_id, PaymentsStageItem.deleted_at.is_(None))
        .order_by(PaymentsStageItem.created_at.asc())
        .limit(max(1, min(int(limit), 150)))
    ).scalars().all()
    queue_errors: dict[UUID, str] = {}
    if run.last_error:
        for item in items:
            if item.queue_id:
                q = db.get(PaymentToClassify, item.queue_id)
                if q and q.last_error:
                    queue_errors[item.id] = q.last_error
    return PaymentRunLiveLogRead(
        run_id=run.id,
        status=run.status,
        total_seen=run.total_seen,
        total_inserted=run.total_inserted,
        total_failed=run.total_failed,
        last_error=run.last_error,
        items=[_stage_item_to_read(db, i, queue_error=queue_errors.get(i.id)) for i in items],
    )


def get_payment_run(db: Session, *, run_id: UUID) -> PaymentRunRead:
    run = db.get(PaymentsStageRun, run_id)
    if not run or run.deleted_at is not None:
        raise LookupError("run_not_found")
    return PaymentRunRead.model_validate(run)


def get_payment_classification_bundle(db: Session, *, item_id: UUID) -> dict:
    item = db.get(PaymentsStageItem, item_id)
    if not item or item.deleted_at is not None:
        raise LookupError("stage_item_not_found")
    bundle = build_payment_classification_bundle(db, item)
    return bundle.model_dump(mode="json")


def update_payment_stage_item(
    db: Session,
    *,
    item_id: UUID,
    entity_kind: str | None = None,
    entity_id: UUID | None = None,
    bank_account_id: UUID | None = None,
    invoice_id: UUID | None = None,
    bb_posting_account: str | None = None,
    prematch_contact_id: UUID | None = None,
    prematch_contact_label: str | None = None,
    account_holder_name: str | None = None,
) -> PaymentStageItemRead:
    item = db.get(PaymentsStageItem, item_id)
    if not item or item.deleted_at is not None:
        raise LookupError("stage_item_not_found")
    if entity_kind is not None:
        item.entity_kind = entity_kind or None
    if entity_id is not None:
        item.entity_id = entity_id
    if bank_account_id is not None:
        if bank_account_id and item.entity_kind and item.entity_id:
            _validate_bank_owner(
                db,
                bank_account_id=bank_account_id,
                entity_kind=item.entity_kind,
                entity_id=item.entity_id,
            )
        item.bank_account_id = bank_account_id
    if invoice_id is not None:
        item.invoice_id = invoice_id
    if bb_posting_account is not None:
        item.bb_posting_account = bb_posting_account or None
    if prematch_contact_id is not None or prematch_contact_label is not None:
        write_entscheidung(
            item,
            {
                "prematch_contact_id": str(prematch_contact_id) if prematch_contact_id else None,
                "prematch_contact_label": prematch_contact_label,
                "manual_contact_override": prematch_contact_id is not None,
            },
        )
    if account_holder_name is not None:
        item.account_holder_name = str(account_holder_name).strip() or None
    reclassify_stage_item(db, item=item)
    db.commit()
    db.refresh(item)
    return _stage_item_to_read(db, item)


def reclassify_payment_stage_item(db: Session, *, item_id: UUID, commit: bool = True) -> PaymentStageItemRead:
    item = db.get(PaymentsStageItem, item_id)
    if not item or item.deleted_at is not None:
        raise LookupError("stage_item_not_found")
    reclassify_stage_item(db, item=item)
    if commit:
        db.commit()
        db.refresh(item)
    return _stage_item_to_read(db, item)


def reclassify_payment_batch(db: Session, *, item_ids: list[UUID]) -> dict:
    results: list[dict] = []
    for item_id in item_ids[:150]:
        try:
            row = reclassify_payment_stage_item(db, item_id=item_id, commit=False)
            results.append({"stage_item_id": str(item_id), "status": "ok", "matching_status": row.matching_status})
        except LookupError:
            results.append({"stage_item_id": str(item_id), "status": "not_found", "matching_status": None})
        except Exception as exc:  # noqa: BLE001
            results.append({"stage_item_id": str(item_id), "status": "error", "message": str(exc)})
    db.commit()
    return {"results": results, "total": len(results)}


def commit_payment_batch(db: Session, *, run_id: UUID, item_ids: list[UUID], dry_run: bool = False) -> dict:
    if not dry_run and not PAYMENTS_COMMIT_ENABLED:
        return {
            "committed": 0,
            "skipped": len(item_ids) if item_ids else 0,
            "errors": ["payments_commit_disabled"],
            "item_results": [
                {"stage_item_id": str(i), "status": "skipped", "message": "payments_commit_disabled"}
                for i in (item_ids or [])
            ],
            "dry_run": False,
            "commit_enabled": False,
        }
    committed = 0
    skipped = 0
    errors: list[str] = []
    item_results: list[dict] = []
    stmt = select(PaymentsStageItem).where(
        PaymentsStageItem.run_id == run_id,
        PaymentsStageItem.deleted_at.is_(None),
    )
    if item_ids:
        stmt = stmt.where(PaymentsStageItem.id.in_(item_ids))
    rows = db.execute(stmt).scalars().all()
    if dry_run:
        item_results = []
        for row in rows:
            sid = str(row.id)
            if not row.commit_eligible:
                item_results.append(
                    {
                        "stage_item_id": sid,
                        "status": "would_skip",
                        "message": ", ".join(row.blocking_reasons or ["not_eligible"]),
                    }
                )
            else:
                item_results.append({"stage_item_id": sid, "status": "would_commit", "message": ""})
        return {
            "committed": 0,
            "skipped": len(rows),
            "errors": [],
            "item_results": item_results,
            "dry_run": True,
            "commit_enabled": PAYMENTS_COMMIT_ENABLED,
        }
    for row in rows:
        sid = str(row.id)
        try:
            if not row.commit_eligible:
                skipped += 1
                msg = ", ".join(row.blocking_reasons or ["not_eligible"])
                item_results.append({"stage_item_id": sid, "status": "skipped", "message": msg})
                continue
            ok = commit_payment_classification(db, row)
            if ok:
                committed += 1
                item_results.append({"stage_item_id": sid, "status": "committed", "message": ""})
            else:
                skipped += 1
                item_results.append({"stage_item_id": sid, "status": "skipped", "message": "commit_gate_failed"})
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{row.id}: {exc}")
            item_results.append({"stage_item_id": sid, "status": "failed", "message": str(exc)})
    db.commit()
    return {
        "committed": committed,
        "skipped": skipped,
        "errors": errors,
        "item_results": item_results,
        "dry_run": False,
        "commit_enabled": PAYMENTS_COMMIT_ENABLED,
    }


def list_committed_payments(db: Session, *, filters: dict) -> dict:
    stmt = select(AccountPayment).where(AccountPayment.deleted_at.is_(None))
    if filters.get("date_from"):
        stmt = stmt.where(AccountPayment.booking_date >= filters["date_from"])
    if filters.get("date_to"):
        stmt = stmt.where(AccountPayment.booking_date <= filters["date_to"])
    if filters.get("entity_kind"):
        stmt = stmt.where(AccountPayment.entity_kind == filters["entity_kind"])
    if filters.get("direction"):
        stmt = stmt.where(AccountPayment.direction == filters["direction"])
    if filters.get("matching_status"):
        stmt = stmt.where(AccountPayment.matching_status == filters["matching_status"])

    page = max(int(filters.get("page") or 1), 1)
    page_size = min(max(int(filters.get("page_size") or 50), 1), 200)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(AccountPayment.booking_date.desc().nullslast()).offset((page - 1) * page_size).limit(page_size)
    ).scalars().all()
    return {
        "items": [PaymentListItemRead.model_validate(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def get_csv_candidates_for_queue_id(db: Session, *, queue_id: UUID) -> list[dict]:
    queue = db.get(PaymentToClassify, queue_id)
    if queue is None:
        raise LookupError("queue_not_found")
    return find_csv_candidates_for_queue(db, queue, limit=10)


def link_csv_reference_to_queue(db: Session, *, reference_id: UUID, queue_id: UUID) -> dict:
    try:
        ref = manual_link_csv_to_queue(db, reference_id=reference_id, queue_id=queue_id)
    except LookupError as exc:
        raise exc
    db.commit()
    return csv_reference_to_summary(ref)


def rematch_csv_references(db: Session) -> dict:
    stats = rematch_unmatched_csv_references(db)
    db.commit()
    return stats
