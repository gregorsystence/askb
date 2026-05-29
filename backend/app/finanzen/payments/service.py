"""Payments stage orchestration and list/commit."""
from __future__ import annotations

import threading
import time
import uuid
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.services.payment_bank_state import resolve_payment_bank_state, sync_stage_item_bank_link
from app.models.banking_account import BankingAccount
from app.models.contractor import Contractor
from app.models.customer import Customer
from app.models.finanzen import (
    AccountPayment,
    PaymentToClassify,
    PaymentsCsvReference,
    PaymentsImportState,
    PaymentsStageItem,
    PaymentsStageRun,
)
from app.models.mandant import Mandant
from app.models.other_contact import OtherContact
from app.models.supplier import Supplier
from app.schemas.finanzen.payments import (
    PaymentBbStatusResponse,
    PaymentListItemRead,
    PaymentMatchCandidateRead,
    PaymentOwnBankDisplay,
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
    payment_commit_eligible,
    read_entscheidung,
    sanitize_payment_blocking_reasons,
    write_entscheidung,
)
from app.services.payments_stage import (
    classify_queue_row,
    commit_payment_classification,
    find_existing_committed_payment,
    reclassify_stage_item,
    sync_payment_own_house_bank,
)
from app.finanzen.payments.sync_bb import SOURCE
from app.services.buchhaltungsbutler_sync.actions import preflight
from app.finanzen.payments.csv_reference_match import (
    csv_cross_reference_stats,
    csv_reference_to_summary,
    find_csv_candidates_for_queue,
    get_linked_csv_reference,
    manual_link_csv_to_queue,
    rematch_unmatched_csv_references,
)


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
    if entity_kind == "other_contact":
        row = db.get(OtherContact, entity_id)
        if not row:
            return None
        return row.contact_label or row.firma or row.email
    if entity_kind == "finanzamt":
        from app.models.finanzen import Finanzamt

        row = db.get(Finanzamt, entity_id)
        return (row.name or row.company) if row else None
    return None


def _owner_kind_matches(entity_kind: str | None, owner_kind: str | None) -> bool:
    if not entity_kind or not owner_kind:
        return False
    kind_map = {
        "kunde": {"kunde", "customer"},
        "lieferant": {"lieferant", "supplier"},
        "subunternehmer": {"subunternehmer", "contractor"},
        "mandant": {"mandant"},
        "other_contact": {"other_contact"},
    }
    allowed = kind_map.get(str(entity_kind).strip().lower(), set())
    return str(owner_kind).lower() in allowed


def _entity_bank_owner_kinds(entity_kind: str | None) -> tuple[str, ...]:
    kind = str(entity_kind or "").strip().lower()
    mapping = {
        "subunternehmer": ("subunternehmer", "contractor"),
        "lieferant": ("lieferant", "supplier"),
        "kunde": ("kunde", "customer"),
        "mandant": ("mandant",),
        "other_contact": ("other_contact",),
    }
    return mapping.get(kind, (kind,)) if kind else tuple()


def _resolve_bank_account_display(db: Session, item: PaymentsStageItem) -> dict | None:
    state = resolve_payment_bank_state(
        db,
        bank_account_id=item.bank_account_id,
        counterparty_iban=item.counterparty_iban,
        counterparty_bic=item.counterparty_bic,
        account_holder_name=item.account_holder_name,
        entity_kind=item.entity_kind,
        entity_id=item.entity_id,
        suggested_bank_account=item.suggested_bank_account if isinstance(item.suggested_bank_account, dict) else None,
    )
    return state.display


def _bank_status_from_display(item: PaymentsStageItem, display: dict | None) -> str:
    if item.bank_account_id:
        status = str((display or {}).get("status") or "")
        if status in {"incomplete", "recorded_foreign"}:
            return "suggested"
        return "linked"
    status = str((display or {}).get("status") or "")
    if status in {"linked", "recorded", "entity_recorded"}:
        return "linked" if status == "linked" else "recorded"
    if status in {"missing", "incomplete", "recorded_foreign"}:
        return "suggested"
    if item.suggested_bank_account:
        return "suggested"
    return "missing"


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


def _repair_stale_stage_matching(db: Session, item: PaymentsStageItem) -> None:
    """Persist bank link + house bank + commit gate — posting only via reclassify."""
    if item.deleted_at is not None:
        return
    sync_stage_item_bank_link(db, item)
    sync_payment_own_house_bank(db, item)
    item.blocking_reasons = sanitize_payment_blocking_reasons(item.blocking_reasons) or None
    item.commit_eligible = payment_commit_eligible(item)


def _repair_stale_bank_link(db: Session, item: PaymentsStageItem) -> None:
    _repair_stale_stage_matching(db, item)


def _stage_item_to_read(db: Session, item: PaymentsStageItem, *, queue_error: str | None = None) -> PaymentStageItemRead:
    _repair_stale_bank_link(db, item)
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
    bank_display = _resolve_bank_account_display(db, item)
    bank_status = _bank_status_from_display(item, bank_display)
    match_source = entscheidung.get("match_source")
    if not match_source and isinstance(item.matching_reasons, dict):
        match_source = item.matching_reasons.get("match_source")
    review_complete = bool(item.entity_kind and item.entity_id and item.bank_account_id)
    payment_preview = build_payment_matching_preview(db, item)
    csv_ref = get_linked_csv_reference(db, queue_id=item.queue_id, bb_payload=item.bb_payload)
    csv_summary = csv_reference_to_summary(csv_ref) if csv_ref else None
    csv_candidates: list[dict] = []
    if not csv_summary and item.queue_id:
        queue_row = db.get(PaymentToClassify, item.queue_id)
        if queue_row:
            csv_candidates = find_csv_candidates_for_queue(db, queue_row, limit=5)
    cleaned_blocking = sanitize_payment_blocking_reasons(item.blocking_reasons)
    commit_eligible = payment_commit_eligible(item, blocking_reasons=cleaned_blocking)
    effective_bank_id = item.bank_account_id
    if not effective_bank_id and bank_display and bank_display.get("bank_account_id"):
        try:
            effective_bank_id = UUID(str(bank_display["bank_account_id"]))
        except (ValueError, TypeError):
            effective_bank_id = None
    data = PaymentStageItemRead.model_validate(item)
    return data.model_copy(
        update={
            "entity_label": _entity_label(db, item.entity_kind, item.entity_id),
            "own_bank_display": _own_bank_display(db, item),
            "match_score": float(match_score) if match_score is not None else payment_preview.get("match_score"),
            "bank_account_status": bank_status,
            "bank_account_display": bank_display,
            "last_error": queue_error,
            "match_candidates": _match_candidates_from_item(item),
            "match_source": match_source,
            "review_complete": review_complete,
            "commit_eligible": commit_eligible,
            "blocking_reasons": cleaned_blocking or None,
            "bank_account_id": str(effective_bank_id) if effective_bank_id else None,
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
    pending = _count("pending")
    staged = _count("staged")
    committed = _count("committed")
    error = _count("error")
    payments_db_count = int(
        db.execute(
            select(func.count()).select_from(AccountPayment).where(AccountPayment.deleted_at.is_(None))
        ).scalar_one()
        or 0
    )

    return PaymentQueueStatsResponse(
        pending=pending,
        staged=staged,
        committed=committed,
        error=error,
        work_queue_open=pending + staged + error,
        imported_committed=committed,
        payments_db_count=payments_db_count,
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


def get_payment_bb_status(db: Session) -> PaymentBbStatusResponse:
    stats = get_payment_queue_stats(db, preview_limit=0)
    state = db.execute(
        select(PaymentsImportState).where(PaymentsImportState.source == SOURCE)
    ).scalar_one_or_none()
    meta = dict(state.meta or {}) if state else {}
    queue_total = int(
        db.execute(select(func.count()).select_from(PaymentToClassify)).scalar_one() or 0
    )
    pf = preflight(db)
    work_open = stats.pending + stats.staged + stats.error
    payments_db_count = int(
        db.execute(
            select(func.count()).select_from(AccountPayment).where(AccountPayment.deleted_at.is_(None))
        ).scalar_one()
        or 0
    )
    return PaymentBbStatusResponse(
        bb_reachable=bool(pf.get("reachable")),
        bb_configured=bool(pf.get("configured")),
        bb_error=pf.get("error") or (state.last_error if state else None),
        pending=stats.pending,
        staged=stats.staged,
        committed=stats.committed,
        error=stats.error,
        queue_total=queue_total,
        work_queue_open=work_open,
        imported_committed=stats.committed,
        payments_db_count=payments_db_count,
        last_sync_at=stats.last_synced_at,
        last_sync_error=stats.last_sync_error,
        last_seen=int(meta.get("last_seen") or 0),
        last_inserted=int(meta.get("last_inserted") or 0),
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


def get_payment_reconnect_candidate(db: Session) -> dict:
    """Prefer active runs; else latest done run that still has commit-eligible stage rows."""
    active = list_active_payment_runs(db)
    if active["count"] > 0:
        return {"run_id": active["runs"][0]["run_id"], "status": active["runs"][0]["status"], "source": "active"}

    row = db.execute(
        select(PaymentsStageRun)
        .join(PaymentsStageItem, PaymentsStageItem.run_id == PaymentsStageRun.id)
        .where(
            PaymentsStageRun.deleted_at.is_(None),
            PaymentsStageRun.status.in_(["done", "paused", "cancelled", "error"]),
            PaymentsStageItem.deleted_at.is_(None),
            PaymentsStageItem.commit_eligible.is_(True),
        )
        .order_by(PaymentsStageRun.finished_at.desc().nullslast(), PaymentsStageRun.started_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        return {"run_id": None, "status": None, "source": "none"}
    pending = db.execute(
        select(func.count())
        .select_from(PaymentsStageItem)
        .where(
            PaymentsStageItem.run_id == row.id,
            PaymentsStageItem.deleted_at.is_(None),
            PaymentsStageItem.commit_eligible.is_(True),
        )
    ).scalar_one()
    return {
        "run_id": str(row.id),
        "status": row.status,
        "source": "done_with_pending",
        "pending_commit": int(pending or 0),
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
    progress = get_payment_run_progress(db, run_id=run_id)
    current_queue_id = progress.current_row.queue_id if progress.current_row else None
    return PaymentRunLiveLogRead(
        run_id=run.id,
        status=run.status,
        total_seen=run.total_seen,
        total_inserted=run.total_inserted,
        total_failed=run.total_failed,
        last_error=run.last_error,
        currently_processing_queue_id=current_queue_id,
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
    payload: dict[str, Any] | None = None,
    **legacy_kwargs: Any,
) -> PaymentStageItemRead:
    patch = {**(payload or {}), **legacy_kwargs}
    item = db.get(PaymentsStageItem, item_id)
    if not item or item.deleted_at is not None:
        raise LookupError("stage_item_not_found")

    entity_patch = "entity_kind" in patch or "entity_id" in patch
    if "entity_kind" in patch:
        item.entity_kind = patch["entity_kind"] or None
    if "entity_id" in patch:
        item.entity_id = patch["entity_id"]
    if entity_patch:
        write_entscheidung(
            item,
            {
                "manual_override": True,
                "invoice_entity_conflict": False,
                "entity_confirmed_by_user": True,
            },
        )
        if "invoice_id" not in patch:
            item.invoice_id = None
    if "bank_account_id" in patch:
        bank_account_id = patch["bank_account_id"]
        if bank_account_id and item.entity_kind and item.entity_id:
            _validate_bank_owner(
                db,
                bank_account_id=bank_account_id,
                entity_kind=item.entity_kind,
                entity_id=item.entity_id,
            )
        item.bank_account_id = bank_account_id
    if "invoice_id" in patch:
        item.invoice_id = patch["invoice_id"]
    if "bb_posting_account" in patch:
        item.bb_posting_account = patch["bb_posting_account"] or None
        write_entscheidung(
            item,
            {
                "bb_posting_account": item.bb_posting_account,
                "bb_posting_account_source": "manual",
                "manual_posting_override": bool(str(patch["bb_posting_account"] or "").strip()),
            },
        )
    if "prematch_contact_id" in patch or "prematch_contact_label" in patch:
        prematch_contact_id = patch.get("prematch_contact_id")
        write_entscheidung(
            item,
            {
                "prematch_contact_id": str(prematch_contact_id) if prematch_contact_id else None,
                "prematch_contact_label": patch.get("prematch_contact_label"),
                "manual_contact_override": prematch_contact_id is not None,
            },
        )
    if "account_holder_name" in patch:
        item.account_holder_name = str(patch["account_holder_name"] or "").strip() or None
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


def reclassify_payment_run(db: Session, *, run_id: UUID) -> dict:
    rows = db.execute(
        select(PaymentsStageItem).where(
            PaymentsStageItem.run_id == run_id,
            PaymentsStageItem.deleted_at.is_(None),
        )
    ).scalars().all()
    item_ids = [row.id for row in rows]
    skipped_manual = 0
    results: list[dict] = []
    for item in rows:
        if _is_manual_row(item):
            skipped_manual += 1
            results.append(
                {
                    "stage_item_id": str(item.id),
                    "status": "skipped_manual",
                    "matching_status": item.matching_status,
                }
            )
            continue
        try:
            reclassify_stage_item(db, item=item)
            results.append(
                {
                    "stage_item_id": str(item.id),
                    "status": "ok",
                    "matching_status": item.matching_status,
                }
            )
        except Exception as exc:  # noqa: BLE001
            results.append({"stage_item_id": str(item.id), "status": "error", "message": str(exc)})
    db.commit()
    return {
        "run_id": str(run_id),
        "total": len(rows),
        "reclassified": sum(1 for r in results if r.get("status") == "ok"),
        "skipped_manual": skipped_manual,
        "results": results,
    }


def _is_manual_row(item: PaymentsStageItem) -> bool:
    entscheidung = read_entscheidung(item)
    return bool(entscheidung.get("manual_override") or entscheidung.get("manual_posting_override"))


def commit_payment_batch(db: Session, *, run_id: UUID, item_ids: list[UUID], dry_run: bool = False) -> dict:
    if not dry_run and not PAYMENTS_COMMIT_ENABLED:
        return {
            "committed": 0,
            "already_committed": 0,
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
    already = 0
    errors: list[str] = []
    item_results: list[dict] = []
    if item_ids:
        rows = db.execute(
            select(PaymentsStageItem).where(
                PaymentsStageItem.id.in_(item_ids),
                PaymentsStageItem.deleted_at.is_(None),
            )
        ).scalars().all()
        rows_by_id = {row.id: row for row in rows}
        target_ids = list(item_ids)
    else:
        rows = db.execute(
            select(PaymentsStageItem).where(
                PaymentsStageItem.run_id == run_id,
                PaymentsStageItem.deleted_at.is_(None),
            )
        ).scalars().all()
        rows_by_id = {row.id: row for row in rows}
        target_ids = list(rows_by_id.keys())

    if dry_run:
        item_results = []
        for row in rows:
            sid = str(row.id)
            sync_stage_item_bank_link(db, row)
            row.blocking_reasons = sanitize_payment_blocking_reasons(row.blocking_reasons) or None
            row.commit_eligible = payment_commit_eligible(row)
            if not payment_commit_eligible(row):
                item_results.append(
                    {
                        "stage_item_id": sid,
                        "status": "would_skip",
                        "message": ", ".join(sanitize_payment_blocking_reasons(row.blocking_reasons) or ["not_eligible"]),
                    }
                )
            else:
                existing = find_existing_committed_payment(
                    db, stage_item_id=row.id, bb_external_id=row.bb_external_id
                )
                if existing:
                    item_results.append({"stage_item_id": sid, "status": "would_commit", "message": "already_in_db"})
                else:
                    item_results.append({"stage_item_id": sid, "status": "would_commit", "message": ""})
        return {
            "committed": 0,
            "skipped": len(rows),
            "already_committed": 0,
            "errors": [],
            "item_results": item_results,
            "dry_run": True,
            "commit_enabled": PAYMENTS_COMMIT_ENABLED,
        }

    for item_id in target_ids:
        sid = str(item_id)
        row = rows_by_id.get(item_id)
        if row is None:
            existing = find_existing_committed_payment(db, stage_item_id=item_id, bb_external_id=None)
            if existing is not None:
                already += 1
                item_results.append(
                    {
                        "stage_item_id": sid,
                        "status": "already_committed",
                        "message": "bereits in banking_account_payments",
                    }
                )
            else:
                skipped += 1
                item_results.append({"stage_item_id": sid, "status": "skipped", "message": "stage_item_not_found"})
            continue
        try:
            with db.begin_nested():
                entscheidung = read_entscheidung(row)
                manual_locked = bool(
                    entscheidung.get("manual_override") or entscheidung.get("manual_posting_override")
                )
                if not manual_locked:
                    reclassify_stage_item(db, item=row)
                sync_stage_item_bank_link(db, row)
                sync_payment_own_house_bank(db, row)
                row.blocking_reasons = sanitize_payment_blocking_reasons(row.blocking_reasons) or None
                row.commit_eligible = payment_commit_eligible(row)
                result = commit_payment_classification(db, row)
                if result == "committed":
                    committed += 1
                    item_results.append({"stage_item_id": sid, "status": "committed", "message": ""})
                elif result == "already_committed":
                    already += 1
                    item_results.append(
                        {
                            "stage_item_id": sid,
                            "status": "already_committed",
                            "message": "bereits in banking_account_payments",
                        }
                    )
                else:
                    skipped += 1
                    msg = ", ".join(sanitize_payment_blocking_reasons(row.blocking_reasons) or ["not_eligible"])
                    item_results.append({"stage_item_id": sid, "status": "skipped", "message": msg or "commit_gate_failed"})
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{row.id}: {exc}")
            item_results.append({"stage_item_id": sid, "status": "failed", "message": str(exc)})
    try:
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        msg = str(exc)
        errors.append(msg)
        for entry in item_results:
            if entry.get("status") in {"committed", "already_committed"}:
                entry["status"] = "failed"
                entry["message"] = msg
        committed = 0
        already = 0
    return {
        "committed": committed,
        "already_committed": already,
        "skipped": skipped,
        "errors": errors,
        "item_results": item_results,
        "dry_run": False,
        "commit_enabled": PAYMENTS_COMMIT_ENABLED,
    }


def delete_committed_payment(db: Session, *, payment_id: UUID) -> dict:
    """Soft-delete committed payment and restore linked stage row for re-commit."""
    payment = db.get(AccountPayment, payment_id)
    if not payment or payment.deleted_at is not None:
        raise LookupError("payment_not_found")
    now = datetime.now(UTC)
    payment.deleted_at = now

    restored_stage_item_id: UUID | None = None
    stage_item = db.get(PaymentsStageItem, payment.stage_item_id) if payment.stage_item_id else None
    if stage_item is not None:
        stage_item.deleted_at = None
        reclassify_stage_item(db, item=stage_item)
        restored_stage_item_id = stage_item.id
        if stage_item.queue_id:
            queue = db.get(PaymentToClassify, stage_item.queue_id)
            if queue:
                queue.status = "staged"
                queue.stage_item_id = stage_item.id
    elif payment.bb_external_id:
        queue = db.execute(
            select(PaymentToClassify).where(PaymentToClassify.bb_external_id == payment.bb_external_id)
        ).scalar_one_or_none()
        if queue and queue.status == "committed":
            queue.status = "pending"
            queue.stage_item_id = None

    refs = db.execute(
        select(PaymentsCsvReference).where(PaymentsCsvReference.matched_account_payment_id == payment.id)
    ).scalars().all()
    for ref in refs:
        ref.matched_account_payment_id = None

    db.commit()
    return {
        "payment_id": str(payment_id),
        "restored_stage_item_id": str(restored_stage_item_id) if restored_stage_item_id else None,
        "run_id": str(stage_item.run_id) if stage_item and stage_item.run_id else None,
    }


def _own_bank_display(db: Session, row) -> PaymentOwnBankDisplay | None:
    bank_id = getattr(row, "own_bank_account_id", None)
    if bank_id:
        bank = db.get(BankingAccount, bank_id)
        if bank and bank.deleted_at is None:
            mandant_label = None
            mandant_id = None
            if str(bank.owner_kind or "").strip().lower() == "mandant" and bank.owner_id:
                mandant_id = bank.owner_id
                mandant = db.get(Mandant, bank.owner_id)
                mandant_label = mandant.company_name if mandant else None
            return PaymentOwnBankDisplay(
                bankname=bank.bankname,
                iban=bank.iban,
                account_holder_name=bank.account_holder_name,
                mandant_id=mandant_id,
                mandant_label=mandant_label,
                own_bank_account_id=bank.id,
            )
    own_iban = getattr(row, "own_iban", None)
    own_holder = getattr(row, "own_account_holder", None)
    if own_iban or own_holder:
        return PaymentOwnBankDisplay(
            iban=own_iban,
            account_holder_name=own_holder,
            mandant_id=getattr(row, "mandant_id", None),
        )
    return None


def _committed_bank_display(db: Session, row: AccountPayment) -> dict | None:
    state = resolve_payment_bank_state(
        db,
        bank_account_id=row.bank_account_id,
        counterparty_iban=row.counterparty_iban,
        counterparty_bic=row.counterparty_bic,
        account_holder_name=row.account_holder_name,
        entity_kind=row.entity_kind,
        entity_id=row.entity_id,
    )
    return state.display


def list_committed_payments(db: Session, *, filters: dict) -> dict:
    stmt = select(AccountPayment).where(AccountPayment.deleted_at.is_(None))
    if filters.get("date_from"):
        stmt = stmt.where(AccountPayment.booking_date >= filters["date_from"])
    if filters.get("date_to"):
        stmt = stmt.where(AccountPayment.booking_date <= filters["date_to"])
    if filters.get("entity_kind"):
        stmt = stmt.where(AccountPayment.entity_kind == filters["entity_kind"])
    if filters.get("entity_id"):
        stmt = stmt.where(AccountPayment.entity_id == UUID(str(filters["entity_id"])))
    if filters.get("direction"):
        stmt = stmt.where(AccountPayment.direction == filters["direction"])
    if filters.get("matching_status"):
        stmt = stmt.where(AccountPayment.matching_status == filters["matching_status"])
    if filters.get("mandant_id"):
        stmt = stmt.where(AccountPayment.mandant_id == UUID(str(filters["mandant_id"])))

    page = max(int(filters.get("page") or 1), 1)
    page_size = min(max(int(filters.get("page_size") or 50), 1), 200)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(AccountPayment.booking_date.desc().nullslast()).offset((page - 1) * page_size).limit(page_size)
    ).scalars().all()
    items: list[PaymentListItemRead] = []
    for row in rows:
        base = PaymentListItemRead.model_validate(row)
        bank_display = _committed_bank_display(db, row)
        items.append(
            base.model_copy(
                update={
                    "own_bank_display": _own_bank_display(db, row),
                    "entity_label": _entity_label(db, row.entity_kind, row.entity_id),
                    "bank_account_display": bank_display,
                }
            )
        )
    return {
        "items": items,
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


def list_payment_posting_accounts(db: Session) -> list[dict]:
    from app.services.payment_posting_match import list_active_posting_accounts

    rows = list_active_posting_accounts(db)
    return [
        {
            "account_number": row.account_number,
            "label_de": row.label_de,
            "label_short": row.label_short,
            "description_de": row.description_de,
            "direction": row.direction,
            "entity_kinds": row.entity_kinds,
            "purpose_patterns": row.purpose_patterns,
            "is_top_match": row.is_top_match,
            "priority": row.priority,
        }
        for row in rows
    ]
