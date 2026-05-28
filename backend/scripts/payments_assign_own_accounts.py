#!/usr/bin/env python3
"""Backfill own_iban / own_account_holder on stage + committed payments from CSV reference."""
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
from app.finanzen.payments.house_accounts import resolve_own_account_from_csv_ref
from app.models.finanzen import AccountPayment, PaymentsCsvReference, PaymentsStageItem
from app.services.payment_bank_state import sync_stage_item_bank_link

PROFILE_SOURCES = frozenset(
    {
        "csv_own_iban",
        "profile_dkb",
        "profile_n26_db",
        "profile_n26_pending",
        "bb_payload_csv_own_iban",
        "bb_payload_profile_dkb",
        "bb_payload_profile_n26_db",
        "bb_payload",
    }
)


def _apply_own_fields(target, resolved) -> bool:
    changed = False
    if resolved.own_iban and str(getattr(target, "own_iban", None) or "") != resolved.own_iban:
        target.own_iban = resolved.own_iban
        changed = True
    if resolved.own_bic and str(getattr(target, "own_bic", None) or "") != resolved.own_bic:
        target.own_bic = resolved.own_bic
        changed = True
    if resolved.own_account_holder and str(getattr(target, "own_account_holder", None) or "") != resolved.own_account_holder:
        target.own_account_holder = resolved.own_account_holder
        changed = True
    payload = dict(getattr(target, "bb_payload", None) or {})
    if resolved.source in PROFILE_SOURCES:
        meta = dict(payload.get("own_account_meta") or {})
        if meta.get("source") != resolved.source:
            meta["source"] = resolved.source
            payload["own_account_meta"] = meta
            target.bb_payload = payload
            changed = True
    return changed


def run_backfill(db, *, reclassify: bool = False, dry_run: bool = False) -> dict:
    from app.services.payments_stage import reclassify_stage_item

    stats = {
        "csv_refs_with_queue": 0,
        "stage_updated_own": 0,
        "stage_updated_bank_link": 0,
        "committed_updated_own": 0,
        "committed_updated_bank_link": 0,
        "n26_pending_no_iban": 0,
        "skipped_no_resolution": 0,
    }

    refs = db.execute(
        select(PaymentsCsvReference).where(PaymentsCsvReference.matched_queue_id.isnot(None))
    ).scalars().all()
    stats["csv_refs_with_queue"] = len(refs)

    seen_queue: set[UUID] = set()
    for ref in refs:
        if not ref.matched_queue_id or ref.matched_queue_id in seen_queue:
            continue
        seen_queue.add(ref.matched_queue_id)
        resolved = resolve_own_account_from_csv_ref(db, ref)
        if not resolved:
            stats["skipped_no_resolution"] += 1
            continue
        if resolved.source == "profile_n26_pending":
            stats["n26_pending_no_iban"] += 1

        stage_rows = db.execute(
            select(PaymentsStageItem).where(
                PaymentsStageItem.queue_id == ref.matched_queue_id,
                PaymentsStageItem.deleted_at.is_(None),
            )
        ).scalars().all()

        for item in stage_rows:
            if _apply_own_fields(item, resolved):
                stats["stage_updated_own"] += 1
            before_bank = item.bank_account_id
            sync_stage_item_bank_link(db, item)
            if item.bank_account_id != before_bank:
                stats["stage_updated_bank_link"] += 1
            if reclassify:
                reclassify_stage_item(db, item=item)

        committed: list[AccountPayment] = []
        if stage_rows:
            stage_ids = [s.id for s in stage_rows]
            committed = list(
                db.execute(
                    select(AccountPayment).where(
                        AccountPayment.deleted_at.is_(None),
                        AccountPayment.stage_item_id.in_(stage_ids),
                    )
                ).scalars().all()
            )
            ext_ids = [s.bb_external_id for s in stage_rows if s.bb_external_id]
            if ext_ids:
                by_ext = db.execute(
                    select(AccountPayment).where(
                        AccountPayment.deleted_at.is_(None),
                        AccountPayment.bb_external_id.in_(ext_ids),
                    )
                ).scalars().all()
                seen = {p.id for p in committed}
                committed.extend(p for p in by_ext if p.id not in seen)

        for payment in committed:
            if _apply_own_fields(payment, resolved):
                stats["committed_updated_own"] += 1
            before_bank = payment.bank_account_id
            sync_stage_item_bank_link(db, payment)
            if payment.bank_account_id != before_bank:
                stats["committed_updated_bank_link"] += 1

    if dry_run:
        db.rollback()
    else:
        db.commit()
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Assign house own_iban from CSV references to payments")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--reclassify", action="store_true", help="Re-run matcher after own_iban patch")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        stats = run_backfill(db, reclassify=args.reclassify, dry_run=args.dry_run)
        if args.dry_run:
            print("DRY RUN — rolled back")
        else:
            print("Backfill committed")
        print(json.dumps(stats, indent=2))
        return 0
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
