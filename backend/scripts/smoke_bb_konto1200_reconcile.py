#!/usr/bin/env python3
"""Reconcile: CSV-Altdaten vs BB Konto-1200-Transaktionen.

Runs a dry-run BB sync, then compares newly fetched rows against existing
payments_csv_reference and committed banking_account_payments to produce
a reconciliation report.

Run from backend/:
    .venv/bin/python -m scripts.smoke_bb_konto1200_reconcile
"""
from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal  # noqa: E402
from app.models.finanzen import (  # noqa: E402
    AccountPayment,
    PaymentsCsvReference,
    PaymentToClassify,
)
from app.finanzen.payments.sync_bb import sync_payments_from_bb  # noqa: E402
from sqlalchemy import func, select, text  # noqa: E402


def _section(title: str) -> None:
    print(f"\n{'=' * 60}\n  {title}\n{'=' * 60}")


def main() -> int:
    db = SessionLocal()

    # ── 1. Current state ─────────────────────────────────────────────────
    _section("1. Aktueller DB-Stand")

    queue_stats = dict(
        db.execute(
            select(PaymentToClassify.status, func.count(PaymentToClassify.id))
            .group_by(PaymentToClassify.status)
        ).all()
    )
    print(f"  payments_to_classify: {dict(queue_stats)}")

    csv_total = db.execute(select(func.count(PaymentsCsvReference.id))).scalar_one()
    csv_profiles = dict(
        db.execute(
            select(PaymentsCsvReference.source_bank_profile, func.count(PaymentsCsvReference.id))
            .group_by(PaymentsCsvReference.source_bank_profile)
        ).all()
    )
    print(f"  payments_csv_reference: {csv_total} total — {dict(csv_profiles)}")

    committed_total = db.execute(
        select(func.count(AccountPayment.id)).where(AccountPayment.deleted_at.is_(None))
    ).scalar_one()
    print(f"  banking_account_payments (committed): {committed_total}")

    # ── 2. BB sync dry-run ───────────────────────────────────────────────
    _section("2. BB Sync Dry-Run (was würde importiert?)")
    result = sync_payments_from_bb(db, dry_run=True, full_backfill=True)
    print(f"  BB date range: {result.get('date_from')} → {result.get('date_to')}")
    print(f"  Seen from BB:  {result.get('seen')}")
    print(f"  Would insert:  {result.get('inserted')}")
    print(f"  Already in DB: {result.get('already_in_db')}")
    print(f"  Account filter:{result.get('account_filter') or 'NONE'}")
    print(f"  Own IBAN:      {result.get('own_iban') or 'NONE'}")
    if result.get("error"):
        print(f"  ERROR: {result['error']}")

    # ── 3. CSV vs committed cross-reference ──────────────────────────────
    _section("3. CSV-Referenzen vs Committed Payments")

    csv_matched_committed = db.execute(
        select(func.count(PaymentsCsvReference.id)).where(
            PaymentsCsvReference.matched_account_payment_id.isnot(None)
        )
    ).scalar_one()
    csv_matched_queue = db.execute(
        select(func.count(PaymentsCsvReference.id)).where(
            PaymentsCsvReference.matched_queue_id.isnot(None),
            PaymentsCsvReference.matched_account_payment_id.is_(None),
        )
    ).scalar_one()
    csv_unmatched = csv_total - csv_matched_committed - csv_matched_queue

    print(f"  CSV matched to committed payment: {csv_matched_committed}")
    print(f"  CSV matched to queue (not yet committed): {csv_matched_queue}")
    print(f"  CSV unmatched (no BB/queue link): {csv_unmatched}")

    # ── 4. Date range overlap ────────────────────────────────────────────
    _section("4. Datumsbereich-Analyse")

    csv_dates = db.execute(
        select(
            func.min(PaymentsCsvReference.booking_date),
            func.max(PaymentsCsvReference.booking_date),
        )
    ).one()
    print(f"  CSV Buchungsdaten: {csv_dates[0]} → {csv_dates[1]}")

    queue_dates = db.execute(
        select(
            func.min(PaymentToClassify.booking_date),
            func.max(PaymentToClassify.booking_date),
        )
    ).one()
    print(f"  Queue Buchungsdaten: {queue_dates[0]} → {queue_dates[1]}")

    committed_dates = db.execute(
        select(
            func.min(AccountPayment.booking_date),
            func.max(AccountPayment.booking_date),
        ).where(AccountPayment.deleted_at.is_(None))
    ).one()
    print(f"  Committed Buchungsdaten: {committed_dates[0]} → {committed_dates[1]}")

    # ── 5. Sample of recent BB transactions ──────────────────────────────
    _section("5. Neueste BB-Queue-Einträge (pending, letzte 10)")

    recent = db.execute(
        select(PaymentToClassify)
        .where(PaymentToClassify.status == "pending")
        .order_by(PaymentToClassify.booking_date.desc().nullslast())
        .limit(10)
    ).scalars().all()

    if recent:
        for r in recent:
            payload = dict(r.raw_payload or {})
            acct = payload.get("bb_own_account") or "-"
            iban = payload.get("bb_own_iban") or "-"
            print(f"  {r.booking_date}  {r.amount:>10}  {r.direction:>8}  {str(r.counterparty_name or '')[:30]:30}  acct={acct}  iban={iban}")
    else:
        print("  Keine pending Queue-Einträge")

    # ── Summary ──────────────────────────────────────────────────────────
    _section("ZUSAMMENFASSUNG")
    print(f"  BB liefert {result.get('seen', 0)} Transaktionen (full backfill)")
    print(f"  Davon neu (nicht in Queue): {result.get('inserted', 0)}")
    print(f"  CSV hat {csv_total} Referenzen ({csv_unmatched} unmatched)")
    print(f"  Committed payments: {committed_total}")
    if result.get("inserted", 0) > 0:
        print("\n  --> ACTION: sync_payments_from_bb(db, full_backfill=True) ausführen")
        print("      um neue BB-Transaktionen in die Queue aufzunehmen.")
    else:
        print("\n  --> Alle BB-Transaktionen sind bereits in der Queue.")
    if csv_unmatched > 0:
        print(f"  --> {csv_unmatched} CSV-Referenzen ohne BB-Match — ggf. manuell verlinken")

    db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
