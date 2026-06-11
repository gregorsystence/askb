#!/usr/bin/env python3
"""Discovery: BB Konto 1200 (Postbank) — probes accounts/get and transactions/get.

Run from backend/:
    .venv/bin/python -m scripts.smoke_bb_konto1200
"""
from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.buchhaltungsbutler import BuchhaltungsButlerClient, BuchhaltungsButlerError  # noqa: E402


TARGET_ACCOUNT = "1200"
ACCOUNT_FIELD_CANDIDATES = [
    "account", "postingaccount_number", "posting_account",
    "account_number", "bank_account", "bank_account_number",
    "bank_account_id", "account_id", "kontonummer",
    "own_iban", "bank_account_iban",
]


def _section(title: str) -> None:
    print(f"\n{'=' * 60}\n  {title}\n{'=' * 60}")


def main() -> int:
    client = BuchhaltungsButlerClient()
    date_to = date.today().isoformat()
    date_from = (date.today() - timedelta(days=90)).isoformat()

    # ── 1. accounts/get — is Konto 1200 present? ─────────────────────────
    _section("1. accounts/get — Konto 1200 vorhanden?")
    try:
        resp = client.request("POST", "accounts/get", data={})
        accounts = list(resp.get("data") or [])
        print(f"  Anzahl Konten: {len(accounts)}")
        found_1200 = None
        for acct in accounts:
            nr = str(acct.get("postingaccount_number") or "").strip()
            name = str(acct.get("name") or "").strip()
            print(f"    Konto {nr:>6}: {name}")
            if nr == TARGET_ACCOUNT:
                found_1200 = acct
        if found_1200:
            print(f"\n  --> Konto {TARGET_ACCOUNT} GEFUNDEN: {found_1200.get('name')}")
            print(f"      Alle Keys: {sorted(found_1200.keys())}")
            print(f"      Payload:   {json.dumps(found_1200, ensure_ascii=False, default=str)[:500]}")
        else:
            print(f"\n  --> Konto {TARGET_ACCOUNT} NICHT GEFUNDEN")
    except BuchhaltungsButlerError as exc:
        print(f"  ERROR: {exc}")

    # ── 2. transactions/get — sample keys for account field ──────────────
    _section("2. transactions/get — Sample (90 Tage, limit 5)")
    account_field_found = None
    own_iban_found = None
    try:
        resp = client.request("POST", "transactions/get", data={
            "date_from": date_from,
            "date_to": date_to,
            "limit": "5",
        })
        rows = resp.get("data") or []
        print(f"  Rows returned: {len(rows)}")
        if rows:
            sample = rows[0]
            print(f"  Sample keys: {sorted(sample.keys())}")
            print(f"  Sample row:  {json.dumps(sample, ensure_ascii=False, default=str)[:600]}")
            for field in ACCOUNT_FIELD_CANDIDATES:
                val = str(sample.get(field) or "").strip()
                if val:
                    print(f"  >>> Account-Feld-Kandidat: '{field}' = '{val}'")
                    if not account_field_found:
                        account_field_found = field
            for row in rows[:3]:
                for field in ACCOUNT_FIELD_CANDIDATES:
                    val = str(row.get(field) or "").strip()
                    if val and field not in (account_field_found or ""):
                        print(f"  >>> (row {rows.index(row)}): '{field}' = '{val}'")
            for row in rows[:3]:
                iban_val = str(row.get("own_iban") or row.get("bank_account_iban") or "").strip()
                if iban_val:
                    own_iban_found = iban_val
                    break
        else:
            print("  Keine Transaktionen in den letzten 90 Tagen")
    except BuchhaltungsButlerError as exc:
        print(f"  ERROR: {exc}")

    # ── 3. server-side filter test ───────────────────────────────────────
    _section("3. transactions/get — server-seitiger Filter-Test")
    for filter_param in ["postingaccount_number", "account", "account_number"]:
        try:
            resp = client.request("POST", "transactions/get", data={
                "date_from": date_from,
                "date_to": date_to,
                "limit": "5",
                filter_param: TARGET_ACCOUNT,
            })
            rows = resp.get("data") or []
            print(f"  Filter '{filter_param}={TARGET_ACCOUNT}': {len(rows)} rows")
            if rows:
                first_acct = str(rows[0].get(account_field_found or "account") or rows[0].get("postingaccount_number") or "").strip()
                print(f"    Erste Zeile account-Feld: '{first_acct}'")
        except BuchhaltungsButlerError as exc:
            print(f"  Filter '{filter_param}={TARGET_ACCOUNT}': ERROR {exc}")

    # ── Summary ──────────────────────────────────────────────────────────
    _section("ZUSAMMENFASSUNG")
    print(f"  Konto 1200 in accounts/get: {'JA' if found_1200 else 'NEIN'}")
    print(f"  Account-Feld in transactions: {account_field_found or 'KEINES GEFUNDEN'}")
    print(f"  Own-IBAN aus transactions:    {own_iban_found or 'KEINE'}")
    print(f"  --> Empfehlung für sync_bb.py: ", end="")
    if account_field_found:
        print(f"Client-Filter auf raw['{account_field_found}'] == '{TARGET_ACCOUNT}'")
    else:
        print("Kein Account-Feld erkannt — weitere Prüfung nötig")

    return 0


if __name__ == "__main__":
    sys.exit(main())
