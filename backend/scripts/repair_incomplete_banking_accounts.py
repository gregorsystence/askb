#!/usr/bin/env python3
"""Repair incomplete banking_accounts rows (IBAN only) via merge_bank_prefill."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.core.db import SessionLocal
from app.finanzen.payments.house_accounts import is_inhaber_private_bank, resolve_kai_other_contact_id
from app.models.banking_account import BankingAccount
from app.services.banking_account_service import enrich_existing_banking_account, is_banking_account_complete, list_incomplete_banking_accounts
from app.services.iban_utils import normalize_iban


def _report_row(db, row: BankingAccount) -> dict:
    kai_id = resolve_kai_other_contact_id(db)
    wrong_owner = (
        str(row.owner_kind or "").strip().lower() == "other_contact"
        and kai_id
        and row.owner_id != kai_id
        and not is_inhaber_private_bank(db, row)
    )
    return {
        "id": str(row.id),
        "iban": row.iban,
        "bankname": row.bankname,
        "bic": row.bic,
        "owner_kind": row.owner_kind,
        "owner_id": str(row.owner_id),
        "account_holder_name": row.account_holder_name,
        "wrong_other_contact_owner": wrong_owner,
        "is_inhaber_private": is_inhaber_private_bank(db, row),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Repair incomplete banking_accounts")
    parser.add_argument("--live", action="store_true", help="Apply enrichments")
    parser.add_argument("--confirm", action="store_true", help="Required with --live")
    parser.add_argument(
        "--unlink-wrong-owner",
        action="store_true",
        help="Soft-delete other_contact rows that are not Kai private IBANs",
    )
    args = parser.parse_args()

    db = SessionLocal()
    try:
        incomplete = list_incomplete_banking_accounts(db)
        report = [_report_row(db, row) for row in incomplete]
        print(json.dumps({"incomplete_count": len(report), "rows": report}, indent=2, ensure_ascii=False))

        if not args.live:
            print("\nDry-run only. Use --live --confirm to apply.")
            return 0
        if not args.confirm:
            print("\nRefusing --live without --confirm")
            return 2

        enriched = 0
        unlinked = 0
        for row in incomplete:
            info = _report_row(db, row)
            if args.unlink_wrong_owner and info["wrong_other_contact_owner"]:
                from datetime import UTC, datetime

                row.deleted_at = datetime.now(UTC)
                db.add(row)
                unlinked += 1
                continue
            before_complete = is_banking_account_complete(row)
            enrich_existing_banking_account(db, row)
            if is_banking_account_complete(row) and not before_complete:
                enriched += 1

        db.commit()
        print(f"\nApplied: enriched={enriched} soft_deleted_wrong_owner={unlinked}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
