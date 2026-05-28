#!/usr/bin/env python3
"""Reconstruct house bank (N26/DKB) from CSV references for stage + committed payments."""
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
    rematch_unmatched_csv_references,
)
from app.finanzen.payments.house_accounts import (
    apply_own_house_bank_to_target,
    resolve_own_house_bank,
    seed_owner_accounts,
)
from app.models.banking_account import BankingAccount
from app.models.finanzen import AccountPayment, PaymentsStageItem

DEFAULT_REPORT = ROOT / "scripts" / "output" / "payments_house_bank_reconstruct.json"


def _bankname_for_id(db, bank_id: UUID | None) -> str | None:
    if not bank_id:
        return None
    bank = db.get(BankingAccount, bank_id)
    if bank and bank.deleted_at is None:
        return bank.bankname
    return None


def _process_row(db, row, *, layer: str) -> dict:
    before_bank_id = getattr(row, "own_bank_account_id", None)
    bb_payload = dict(getattr(row, "bb_payload", None) or {})

    csv_ref, link_source = find_csv_ref_for_payment_row(db, row)
    if csv_ref:
        row.bb_payload = enrich_bb_payload_from_csv_ref(bb_payload, csv_ref, link_source=link_source or "unknown")
        bb_payload = row.bb_payload

    resolution = resolve_own_house_bank(
        db,
        own_iban=getattr(row, "own_iban", None),
        queue_id=getattr(row, "queue_id", None),
        bb_payload=bb_payload,
    )

    status = "unresolved"
    if resolution and resolution.own_bank_account_id:
        changed = apply_own_house_bank_to_target(row, resolution)
        if before_bank_id == resolution.own_bank_account_id and not changed:
            status = "already_ok"
        else:
            status = "updated"
    elif before_bank_id:
        status = "already_ok"

    return {
        "payment_id": str(row.id),
        "layer": layer,
        "booking_date": str(getattr(row, "booking_date", None) or ""),
        "amount": float(row.amount) if getattr(row, "amount", None) is not None else None,
        "counterparty": (getattr(row, "counterparty_name", None) or "")[:120],
        "csv_filename": csv_ref.source_filename if csv_ref else None,
        "csv_profile": csv_ref.source_bank_profile if csv_ref else bb_payload.get("csv_source_bank_profile"),
        "csv_link_source": link_source,
        "own_bank_account_id": str(row.own_bank_account_id) if row.own_bank_account_id else None,
        "bankname": _bankname_for_id(db, row.own_bank_account_id),
        "resolution_source": resolution.source if resolution else None,
        "status": status,
    }


def reconstruct(
    db,
    *,
    dry_run: bool,
    stage_only: bool,
    committed_only: bool,
    rematch_csv: bool,
    limit: int | None,
) -> dict:
    summary: Counter = Counter()
    rows_out: list[dict] = []

    seed_stats = seed_owner_accounts(db)
    summary["seed_accounts"] = len(seed_stats.get("accounts") or [])

    if rematch_csv:
        rematch_stats = rematch_unmatched_csv_references(db)
        summary.update({f"rematch_{k}": v for k, v in rematch_stats.items()})

    if not committed_only:
        stage_rows = db.execute(
            select(PaymentsStageItem)
            .where(PaymentsStageItem.deleted_at.is_(None))
            .order_by(PaymentsStageItem.booking_date.desc().nullslast())
        ).scalars().all()
        if limit:
            stage_rows = stage_rows[:limit]
        summary["stage_total"] = len(stage_rows)
        for row in stage_rows:
            entry = _process_row(db, row, layer="stage")
            rows_out.append(entry)
            summary[entry["status"]] += 1
            profile = entry.get("csv_profile") or "unknown"
            summary[f"profile_{profile}"] += 1

    if not stage_only:
        committed_rows = db.execute(
            select(AccountPayment)
            .where(AccountPayment.deleted_at.is_(None))
            .order_by(AccountPayment.booking_date.desc().nullslast())
        ).scalars().all()
        if limit:
            committed_rows = committed_rows[:limit]
        summary["committed_total"] = len(committed_rows)
        for row in committed_rows:
            entry = _process_row(db, row, layer="committed")
            rows_out.append(entry)
            summary[entry["status"]] += 1
            profile = entry.get("csv_profile") or "unknown"
            summary[f"profile_{profile}"] += 1

    if dry_run:
        db.rollback()
    else:
        db.commit()

    return {
        "dry_run": dry_run,
        "summary": dict(summary),
        "rows": rows_out,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconstruct house bank from CSV for payment rows")
    parser.add_argument("--dry-run", action="store_true", help="Report only, no DB writes")
    parser.add_argument("--stage-only", action="store_true")
    parser.add_argument("--committed-only", action="store_true")
    parser.add_argument("--rematch-csv", action="store_true", help="Re-match unmatched CSV refs to queue first")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--report", type=str, default=str(DEFAULT_REPORT))
    args = parser.parse_args()

    db = SessionLocal()
    try:
        report = reconstruct(
            db,
            dry_run=args.dry_run,
            stage_only=args.stage_only,
            committed_only=args.committed_only,
            rematch_csv=args.rematch_csv,
            limit=args.limit,
        )
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

        summary = report["summary"]
        print(f"payments_reconstruct_house_bank: dry_run={report['dry_run']}")
        print(f"  updated={summary.get('updated', 0)} already_ok={summary.get('already_ok', 0)} unresolved={summary.get('unresolved', 0)}")
        print(f"  profile_n26={summary.get('profile_n26', 0)} profile_dkb={summary.get('profile_dkb', 0)}")
        print(f"  report={report_path}")

        samples = [r for r in report["rows"] if r["status"] == "updated"][:5]
        for sample in samples:
            print(
                f"  sample {sample['layer']} {sample['booking_date']} "
                f"{sample['csv_filename']} -> {sample['bankname']} ({sample['resolution_source']})"
            )
        return 0
    except Exception as exc:
        db.rollback()
        print(f"payments_reconstruct_house_bank FAILED: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
