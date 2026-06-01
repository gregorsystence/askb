#!/usr/bin/env python3
"""Check last booking date per DKB IBAN from payments_csv_reference.

Shows per-account min/max booking date, row count, last import batch and filename.
Useful to know which period still needs to be imported.

Usage:
  python scripts/check_dkb_last_booking_date.py
  python scripts/check_dkb_last_booking_date.py --profile dkb     # default
  python scripts/check_dkb_last_booking_date.py --profile n26
  python scripts/check_dkb_last_booking_date.py --all-profiles
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.models.finanzen import PaymentsCsvReference


def main() -> None:
    parser = argparse.ArgumentParser(description="DKB CSV last booking date check")
    parser.add_argument("--profile", default="dkb", help="Bank profile filter (default: dkb)")
    parser.add_argument("--all-profiles", action="store_true", help="Show all profiles")
    args = parser.parse_args()

    with SessionLocal() as db:
        profile_filter = None if args.all_profiles else args.profile

        # Per own-IBAN summary
        q = (
            select(
                PaymentsCsvReference.own_iban,
                PaymentsCsvReference.source_bank_profile,
                func.min(PaymentsCsvReference.booking_date).label("first_booking"),
                func.max(PaymentsCsvReference.booking_date).label("last_booking"),
                func.count().label("total_rows"),
                func.count(PaymentsCsvReference.booking_date).label("rows_with_date"),
            )
            .group_by(
                PaymentsCsvReference.own_iban,
                PaymentsCsvReference.source_bank_profile,
            )
            .order_by(func.max(PaymentsCsvReference.booking_date).desc())
        )
        if profile_filter:
            q = q.where(PaymentsCsvReference.source_bank_profile == profile_filter)

        rows = db.execute(q).all()

        if not rows:
            label = f"profile={profile_filter}" if profile_filter else "all profiles"
            print(f"Keine Einträge in payments_csv_reference für {label}.")
            return

        print(f"\n{'='*72}")
        print(f"  Kontoauszüge — {'alle Profile' if args.all_profiles else args.profile.upper()}")
        print(f"{'='*72}")
        for row in rows:
            iban = row.own_iban or "(kein IBAN)"
            profile = row.source_bank_profile
            print(f"\n  IBAN:      {iban}  [{profile}]")
            print(f"  Zeitraum:  {row.first_booking}  →  {row.last_booking}")
            print(f"  Zeilen:    {row.rows_with_date}/{row.total_rows} mit Buchungsdatum")

        # Per-batch detail
        print(f"\n{'='*72}")
        print("  Import-Batches (neueste zuerst)")
        print(f"{'='*72}")

        bq = (
            select(
                PaymentsCsvReference.import_batch_id,
                PaymentsCsvReference.source_filename,
                PaymentsCsvReference.source_bank_profile,
                PaymentsCsvReference.own_iban,
                func.min(PaymentsCsvReference.booking_date).label("first_booking"),
                func.max(PaymentsCsvReference.booking_date).label("last_booking"),
                func.count().label("rows"),
                func.min(PaymentsCsvReference.created_at).label("imported_at"),
            )
            .group_by(
                PaymentsCsvReference.import_batch_id,
                PaymentsCsvReference.source_filename,
                PaymentsCsvReference.source_bank_profile,
                PaymentsCsvReference.own_iban,
            )
            .order_by(func.max(PaymentsCsvReference.booking_date).desc())
        )
        if profile_filter:
            bq = bq.where(PaymentsCsvReference.source_bank_profile == profile_filter)

        batches = db.execute(bq).all()
        for b in batches:
            print(
                f"\n  Datei:     {b.source_filename}"
                f"\n  Batch-ID:  {b.import_batch_id}"
                f"\n  Profil:    {b.source_bank_profile} | IBAN: {b.own_iban or '—'}"
                f"\n  Zeitraum:  {b.first_booking}  →  {b.last_booking}  ({b.rows} Zeilen)"
                f"\n  Importiert:{b.imported_at}"
            )


if __name__ == "__main__":
    main()
