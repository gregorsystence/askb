#!/usr/bin/env python3
"""Seed Kai Bischoff (other_contact) + house/private banking_accounts for payments."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.finanzen.payments.house_accounts import seed_owner_accounts
from app.services.iban_utils import normalize_iban


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed ASKB house + Kai private banking accounts")
    parser.add_argument("--dry-run", action="store_true", help="Preview without commit")
    parser.add_argument("--n26-iban", default=None, help="N26 Geschäftskonto IBAN (optional, can add later)")
    args = parser.parse_args()

    n26_iban = normalize_iban(args.n26_iban) if args.n26_iban else None

    db = SessionLocal()
    try:
        stats = seed_owner_accounts(db, n26_iban=n26_iban)
        if args.dry_run:
            db.rollback()
            print("DRY RUN — no changes committed")
        else:
            db.commit()
            print("Seed committed")
        print(json.dumps(stats, indent=2, ensure_ascii=False))
        return 0
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
