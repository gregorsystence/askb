#!/usr/bin/env python3
"""One-time backfill: N26/DKB house bank on committed payments (banking_account_payments)."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.finanzen.payments.csv_reference_match import (
    enrich_bb_payload_from_csv_ref,
    find_csv_ref_for_payment_row,
)
from app.finanzen.payments.house_accounts import (
    apply_own_house_bank_to_target,
    resolve_own_house_bank,
    seed_owner_accounts,
)
from app.models.banking_account import BankingAccount
from app.models.finanzen import AccountPayment, PaymentsStageItem

DEFAULT_REPORT = ROOT / "scripts" / "output" / "payments_committed_house_bank.json"


def _bank_profile_label(db, bank_id: UUID | None) -> str | None:
    if not bank_id:
        return None
    bank = db.get(BankingAccount, bank_id)
    if not bank or bank.deleted_at is not None:
        return None
    name = str(bank.bankname or "").lower()
    if "n26" in name:
        return "n26"
    if "kreditbank" in name or "dkb" in name:
        return "dkb"
    return bank.bankname


def _resolve_queue_id(db, row) -> UUID | None:
    queue_id = getattr(row, "queue_id", None)
    if queue_id:
        return queue_id
    stage_item_id = getattr(row, "stage_item_id", None)
    if not stage_item_id:
        return None
    stage = db.get(PaymentsStageItem, stage_item_id)
    return stage.queue_id if stage else None


def _enrich_row_from_csv(db, row) -> None:
    payload = dict(getattr(row, "bb_payload", None) or {})
    if str(payload.get("csv_source_bank_profile") or "").strip():
        return
    ref, link_source = find_csv_ref_for_payment_row(db, row)
    if not ref:
        return
    row.bb_payload = enrich_bb_payload_from_csv_ref(
        payload,
        ref,
        link_source=link_source or "backfill",
    )


def _backfill_row(db, row, stats: Counter, unresolved_samples: list) -> bool:
    before_id = getattr(row, "own_bank_account_id", None)
    _enrich_row_from_csv(db, row)
    queue_id = _resolve_queue_id(db, row)
    resolution = resolve_own_house_bank(
        db,
        own_iban=getattr(row, "own_iban", None),
        queue_id=queue_id,
        bb_payload=getattr(row, "bb_payload", None),
    )
    if not resolution or not resolution.own_bank_account_id:
        stats["unresolved"] += 1
        if len(unresolved_samples) < 25:
            unresolved_samples.append(
                {
                    "id": str(getattr(row, "id", "")),
                    "booking_date": str(getattr(row, "booking_date", None) or ""),
                    "amount": float(row.amount) if getattr(row, "amount", None) is not None else None,
                    "counterparty": getattr(row, "counterparty_name", None),
                    "bb_external_id": getattr(row, "bb_external_id", None),
                }
            )
        return False

    profile = _bank_profile_label(db, resolution.own_bank_account_id)
    if profile == "n26":
        stats["n26"] += 1
    elif profile == "dkb":
        stats["dkb"] += 1

    changed = apply_own_house_bank_to_target(row, resolution)
    if resolution.own_bank_account_id != before_id:
        changed = True
    stats[resolution.source] += 1
    if before_id == resolution.own_bank_account_id and not changed:
        stats["already_ok"] += 1
    elif changed:
        stats["updated"] += 1
    return changed


def backfill_committed(db, *, dry_run: bool) -> dict:
    stats: Counter = Counter()
    unresolved_samples: list[dict] = []
    rows = db.execute(
        select(AccountPayment).where(AccountPayment.deleted_at.is_(None))
    ).scalars().all()
    stats["total"] = len(rows)
    for row in rows:
        _backfill_row(db, row, stats, unresolved_samples)
    result = dict(stats)
    result["unresolved_samples"] = unresolved_samples
    if dry_run:
        db.rollback()
    return result


def backfill_stage(db, *, dry_run: bool) -> dict:
    stats: Counter = Counter()
    unresolved_samples: list[dict] = []
    rows = db.execute(
        select(PaymentsStageItem).where(PaymentsStageItem.deleted_at.is_(None))
    ).scalars().all()
    stats["total"] = len(rows)
    for row in rows:
        _backfill_row(db, row, stats, unresolved_samples)
    result = dict(stats)
    result["unresolved_samples"] = unresolved_samples
    if dry_run:
        db.rollback()
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill N26/DKB own_bank_account_id on payment rows")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--stage-only", action="store_true")
    parser.add_argument("--include-stage", action="store_true", help="Also backfill payments_stage_items")
    parser.add_argument("--n26-iban", default=None, help="Optional N26 IBAN to seed on mandant house account")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args()

    db = SessionLocal()
    try:
        seed_stats = seed_owner_accounts(db, n26_iban=args.n26_iban)
        report = {"dry_run": args.dry_run, "seed": seed_stats}
        if args.stage_only or args.include_stage:
            report["stage"] = backfill_stage(db, dry_run=args.dry_run)
        if not args.stage_only:
            report["committed"] = backfill_committed(db, dry_run=args.dry_run)
        if not args.dry_run:
            db.commit()
        else:
            db.rollback()

        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(report, indent=2, ensure_ascii=False))
        print(f"\nReport: {args.report}")
        return 0
    except Exception as exc:
        db.rollback()
        print(f"payments_backfill_own_house_bank FAILED: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
