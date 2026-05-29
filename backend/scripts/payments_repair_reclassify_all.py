#!/usr/bin/env python3
"""One-time repair: reclassify all payment rows (stage + committed) with current matcher."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.finanzen.payments.house_accounts import resolve_own_account_for_item
from app.models.finanzen import AccountPayment, PaymentsStageItem
from app.services.matchers.payment_bool import PaymentContext, evaluate_payment
from app.services.payments_stage import (
    _resolve_context_own_iban,
    apply_decision_to_stage_item,
    reclassify_stage_item,
    sync_payment_account_holder,
    sync_payment_own_account_holder,
    sync_payment_own_iban,
)


def _entscheidung_from_row(row) -> dict:
    mr = getattr(row, "matching_reasons", None) or {}
    if not isinstance(mr, dict):
        return {}
    return dict(mr.get("entscheidung") or mr)


def _is_manual_row(row) -> bool:
    entscheidung = _entscheidung_from_row(row)
    return bool(entscheidung.get("manual_override") or entscheidung.get("manual_posting_override"))


def _build_ctx_from_stage(db, item: PaymentsStageItem) -> PaymentContext:
    sync_payment_own_iban(db, item)
    sync_payment_own_account_holder(db, item)
    sync_payment_account_holder(db, item)
    entscheidung = _entscheidung_from_row(item)
    manual = bool(entscheidung.get("manual_override"))
    return PaymentContext(
        counterparty_name=item.counterparty_name,
        counterparty_iban=item.counterparty_iban,
        counterparty_bic=item.counterparty_bic,
        direction=item.direction,
        purpose=item.purpose,
        bb_payload=item.bb_payload,
        own_iban=_resolve_context_own_iban(db, item),
        queue_id=item.queue_id,
        account_holder_name=item.account_holder_name,
        entity_kind_override=item.entity_kind if manual else None,
        entity_id_override=item.entity_id if manual else None,
        bank_account_id_override=item.bank_account_id,
        invoice_id_override=item.invoice_id,
        existing_entscheidung=entscheidung,
        bb_posting_account_override=item.bb_posting_account if entscheidung.get("manual_posting_override") else None,
        bb_posting_account_manual_override=bool(entscheidung.get("manual_posting_override")),
    )


def _apply_decision_to_committed(payment: AccountPayment, decision) -> None:
    payment.own_iban = decision.own_iban
    payment.own_bic = decision.own_bic
    payment.own_account_holder = decision.own_account_holder
    payment.entity_kind = decision.entity_kind
    payment.entity_id = decision.entity_id
    payment.entity_role = decision.entity_role
    payment.bank_account_id = decision.bank_account_id
    payment.invoice_id = decision.invoice_id
    payment.invoice_nr_extracted = decision.invoice_nr_extracted
    payment.bb_posting_account = decision.bb_posting_account
    payment.matching_status = decision.matching_status
    payment.matching_reasons = decision.matching_reasons


def _sync_committed_own_fields(db, payment: AccountPayment) -> None:
    if str(payment.own_account_holder or "").strip():
        return
    resolved = resolve_own_account_for_item(db, queue_id=None, bb_payload=payment.bb_payload)
    if resolved and resolved.own_account_holder:
        payment.own_account_holder = resolved.own_account_holder
    if resolved and resolved.own_iban and not str(payment.own_iban or "").strip():
        payment.own_iban = resolved.own_iban
    if resolved and resolved.own_bic and not str(payment.own_bic or "").strip():
        payment.own_bic = resolved.own_bic


def _row_snapshot(row) -> dict:
    entscheidung = _entscheidung_from_row(row)
    return {
        "entity": (getattr(row, "entity_kind", None), str(getattr(row, "entity_id", None) or "")),
        "posting": str(getattr(row, "bb_posting_account", None) or ""),
        "posting_source": entscheidung.get("bb_posting_account_source"),
        "match_source": entscheidung.get("match_source"),
    }


def repair_stage_items(db, *, dry_run: bool) -> dict:
    stats = {
        "total": 0,
        "updated": 0,
        "skipped_manual": 0,
        "stale_invoice_conflict_before": 0,
        "stale_invoice_conflict_after": 0,
        "samples": [],
    }
    rows = db.execute(
        select(PaymentsStageItem).where(PaymentsStageItem.deleted_at.is_(None)).order_by(PaymentsStageItem.booking_date.desc())
    ).scalars().all()
    stats["total"] = len(rows)
    for item in rows:
        ents_before = _entscheidung_from_row(item)
        if ents_before.get("invoice_entity_conflict"):
            stats["stale_invoice_conflict_before"] += 1
        if _is_manual_row(item):
            stats["skipped_manual"] += 1
            continue
        before = _row_snapshot(item)
        if dry_run:
            ctx = _build_ctx_from_stage(db, item)
            decision = evaluate_payment(ctx, db)
            after = {
                "entity": (decision.entity_kind, str(decision.entity_id or "")),
                "posting": str(decision.bb_posting_account or ""),
                "posting_source": decision.bb_posting_account_source,
                "match_source": decision.match_source,
            }
            if decision.invoice_entity_conflict:
                stats["stale_invoice_conflict_after"] += 1
        else:
            reclassify_stage_item(db, item=item)
            after = _row_snapshot(item)
            ents_after = _entscheidung_from_row(item)
            if ents_after.get("invoice_entity_conflict"):
                stats["stale_invoice_conflict_after"] += 1
        if before != after and len(stats["samples"]) < 30:
            stats["samples"].append(
                {
                    "id": str(item.id),
                    "counterparty": item.counterparty_name,
                    "before": before,
                    "after": after,
                }
            )
        if before != after:
            stats["updated"] += 1
    return stats


def repair_committed_payments(db, *, dry_run: bool) -> dict:
    stats = {"total": 0, "updated": 0, "skipped_manual": 0, "samples": []}
    rows = db.execute(
        select(AccountPayment).where(AccountPayment.deleted_at.is_(None)).order_by(AccountPayment.booking_date.desc())
    ).scalars().all()
    stats["total"] = len(rows)
    for payment in rows:
        if _is_manual_row(payment):
            stats["skipped_manual"] += 1
            continue
        _sync_committed_own_fields(db, payment)
        before = _row_snapshot(payment)
        entscheidung = _entscheidung_from_row(payment)
        ctx = PaymentContext(
            counterparty_name=payment.counterparty_name,
            counterparty_iban=payment.counterparty_iban,
            counterparty_bic=payment.counterparty_bic,
            direction=payment.direction,
            purpose=payment.purpose,
            bb_payload=payment.bb_payload,
            own_iban=payment.own_iban,
            account_holder_name=getattr(payment, "account_holder_name", None),
            bank_account_id_override=payment.bank_account_id,
            invoice_id_override=payment.invoice_id,
            existing_entscheidung=entscheidung,
            bb_posting_account_override=payment.bb_posting_account if entscheidung.get("manual_posting_override") else None,
            bb_posting_account_manual_override=bool(entscheidung.get("manual_posting_override")),
        )
        decision = evaluate_payment(ctx, db)
        after = {
            "entity": (decision.entity_kind, str(decision.entity_id or "")),
            "posting": str(decision.bb_posting_account or ""),
            "posting_source": decision.bb_posting_account_source,
            "match_source": decision.match_source,
        }
        if before != after:
            stats["updated"] += 1
            if len(stats["samples"]) < 30:
                stats["samples"].append(
                    {
                        "id": str(payment.id),
                        "date": str(payment.booking_date),
                        "counterparty": payment.counterparty_name,
                        "before": before,
                        "after": after,
                    }
                )
        if not dry_run:
            _apply_decision_to_committed(payment, decision)
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Reclassify all payment DB rows (one-time repair)")
    parser.add_argument("--live", action="store_true", help="Apply writes (default is dry-run report)")
    parser.add_argument("--confirm", action="store_true", help="Required with --live")
    parser.add_argument("--stage-only", action="store_true")
    parser.add_argument("--committed-only", action="store_true")
    args = parser.parse_args()

    dry_run = not args.live
    if args.live and not args.confirm:
        print("payments_repair_reclassify_all: --live requires --confirm", file=sys.stderr)
        return 2

    db = SessionLocal()
    report: dict = {"dry_run": dry_run}
    try:
        if not args.committed_only:
            report["stage"] = repair_stage_items(db, dry_run=dry_run)
        if not args.stage_only:
            report["committed"] = repair_committed_payments(db, dry_run=dry_run)
        if dry_run:
            db.rollback()
        else:
            db.commit()
        out_path = ROOT / "scripts" / "output" / "payments_repair_reclassify_report.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps({**report, "report_path": str(out_path)}, indent=2, ensure_ascii=False))
        return 0
    except Exception as exc:
        db.rollback()
        print(f"payments_repair_reclassify_all FAILED: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
