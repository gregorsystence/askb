#!/usr/bin/env python3
"""Smoke: ATM cash withdrawal detection + CSV audit (Sparkasse Wittenberg, DKB ISSUER)."""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.other_contact import OtherContact
from app.services.matchers.payment_bool import PaymentContext, evaluate_payment
from app.services.payment_atm_detect import is_atm_cash_withdrawal
from app.services.payment_posting_match import resolve_posting_account_suggestion

DATASTORE = ROOT.parent / "datastore" / "import_payments"


def _find_kai_other_contact(db) -> OtherContact | None:
    for row in db.execute(select(OtherContact).where(OtherContact.deleted_at.is_(None))).scalars().all():
        label = str(row.contact_label or row.firma or row.email or "").lower()
        if "kai" in label and "bischoff" in label:
            return row
    return None


def _assert_atm_case(
    name: str,
    *,
    db,
    kai_id,
    counterparty: str,
    direction: str = "outbound",
    purpose: str = "",
    counterparty_iban: str | None = None,
    bb_payload: dict | None = None,
    expect_match: bool,
) -> None:
    ctx = PaymentContext(
        counterparty_name=counterparty,
        counterparty_iban=counterparty_iban,
        direction=direction,
        purpose=purpose,
        bb_payload=bb_payload,
    )
    detected = is_atm_cash_withdrawal(
        counterparty_name=counterparty,
        counterparty_iban=counterparty_iban,
        purpose=purpose,
        direction=direction,
        bb_payload=bb_payload,
    )
    if detected != expect_match:
        raise AssertionError(f"{name}: expected detect={expect_match}, got {detected}")

    decision = evaluate_payment(ctx, db)
    posting = resolve_posting_account_suggestion(
        db,
        purpose=purpose,
        counterparty_name=counterparty,
        counterparty_iban=counterparty_iban,
        direction=direction,
        entity_kind=decision.entity_kind,
        entity_id=decision.entity_id,
        invoice_id=None,
        invoice_entity_conflict=False,
        manual_override=False,
        existing_account=None,
        bb_payload=bb_payload,
    )

    if expect_match:
        if decision.entity_kind != "other_contact" or decision.entity_id != kai_id:
            raise AssertionError(
                f"{name}: expected other_contact/Kai, got {decision.entity_kind}/{decision.entity_id}"
            )
        if decision.match_source != "rule_atm_privatentnahme":
            raise AssertionError(f"{name}: expected rule_atm_privatentnahme, got {decision.match_source}")
        if posting.get("bb_posting_account") != "1800":
            raise AssertionError(f"{name}: expected posting 1800, got {posting}")
        if posting.get("bb_posting_account_source") != "rule_atm_privatentnahme":
            raise AssertionError(f"{name}: expected posting source rule_atm_privatentnahme")
        bank_ampel = (decision.field_signals.get("ampel") or {}).get("bank")
        if bank_ampel != "not_required":
            raise AssertionError(f"{name}: expected bank ampel not_required, got {bank_ampel!r}")
        print(f"OK  {name}: entity={decision.entity_kind} posting=1800 source={decision.match_source}")
    else:
        if decision.match_source == "rule_atm_privatentnahme":
            raise AssertionError(f"{name}: must not match rule_atm_privatentnahme")
        if posting.get("bb_posting_account_source") == "rule_atm_privatentnahme":
            raise AssertionError(f"{name}: must not get ATM posting rule")
        print(f"OK  {name}: no ATM match (source={decision.match_source})")


def run_golden_cases(db) -> None:
    kai = _find_kai_other_contact(db)
    if kai is None:
        raise RuntimeError("other_contact Kai Bischoff not found")

    _assert_atm_case(
        "N26 Sparkasse Wittenberg 2025-02-04",
        db=db,
        kai_id=kai.id,
        counterparty="SPARKASSE WITTENBERG",
        purpose="",
        bb_payload={"csv_transaction_type": "Presentment"},
        expect_match=True,
    )
    _assert_atm_case(
        "DKB ISSUER Fremdentgelt",
        db=db,
        kai_id=kai.id,
        counterparty="ISSUER",
        purpose="SPK WB//SPARKASSE WITTENBERG/DE Fremdentgelt 4,95 EUR",
        bb_payload={"csv_transaction_type": "Debit"},
        expect_match=True,
    )
    _assert_atm_case(
        "Negativ MSFT Presentment",
        db=db,
        kai_id=kai.id,
        counterparty="MSFT * E0400W2K4D",
        purpose="",
        bb_payload={"csv_transaction_type": "Presentment"},
        expect_match=False,
    )
    _assert_atm_case(
        "Negativ Finanzamt Wittenberg mit IBAN",
        db=db,
        kai_id=kai.id,
        counterparty="Finanzamt Wittenberg",
        counterparty_iban="DE12345678901234567890",
        purpose="USt",
        bb_payload={"csv_transaction_type": "Credit Transfer"},
        expect_match=False,
    )


def _parse_csv_row(profile: str, row: dict) -> dict | None:
    if profile == "n26":
        return {
            "booking_date": row.get("Booking Date") or row.get("Datum"),
            "counterparty": (row.get("Partner Name") or row.get("Empfänger") or "").strip(),
            "purpose": (row.get("Payment Reference") or row.get("Verwendungszweck") or "").strip(),
            "amount": row.get("Amount (EUR)") or row.get("Betrag (EUR)"),
            "transaction_type": (row.get("Type") or row.get("Typ") or "").strip(),
            "counterparty_iban": (row.get("Partner Iban") or row.get("Partner IBAN") or "").strip(),
        }
    if profile == "dkb":
        return {
            "booking_date": row.get("Buchungstag") or row.get("Datum"),
            "counterparty": (row.get("Empfänger") or row.get("Auftraggeber") or "").strip(),
            "purpose": (row.get("Verwendungszweck") or "").strip(),
            "amount": row.get("Betrag (EUR)") or row.get("Betrag"),
            "transaction_type": (row.get("Umsatztyp") or row.get("Typ") or "").strip(),
            "counterparty_iban": (row.get("Empfänger IBAN") or row.get("IBAN") or "").strip(),
        }
    return None


def _detect_profile(path: Path) -> str:
    name = path.name.upper()
    if "N26" in name:
        return "n26"
    if "DKB" in name:
        return "dkb"
    return "unknown"


def audit_csv_files() -> list[dict]:
    hits: list[dict] = []
    if not DATASTORE.is_dir():
        print(f"WARN: CSV directory missing: {DATASTORE}")
        return hits

    for path in sorted(DATASTORE.glob("*.csv")):
        profile = _detect_profile(path)
        if profile == "unknown":
            continue
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                parsed = _parse_csv_row(profile, row)
                if not parsed:
                    continue
                amount_raw = str(parsed.get("amount") or "").replace(",", ".")
                try:
                    amount = float(amount_raw)
                except ValueError:
                    continue
                if amount >= 0:
                    continue
                bb_payload = {"csv_transaction_type": parsed.get("transaction_type")}
                if is_atm_cash_withdrawal(
                    counterparty_name=parsed.get("counterparty"),
                    counterparty_iban=parsed.get("counterparty_iban") or None,
                    purpose=parsed.get("purpose"),
                    direction="outbound",
                    bb_payload=bb_payload,
                ):
                    hits.append(
                        {
                            "file": path.name,
                            "profile": profile,
                            "date": parsed.get("booking_date"),
                            "amount": amount,
                            "counterparty": parsed.get("counterparty"),
                            "transaction_type": parsed.get("transaction_type"),
                        }
                    )
    return hits


def print_ops_checklist() -> None:
    print()
    print("=== Ops checklist (after deploy) ===")
    print("1. Reclassify stage items: counterparty contains 'SPARKASSE WITTENBERG' or DKB ISSUER ATM rows.")
    print("2. Run: python backend/scripts/payments_repair_reclassify_all.py (or batch reclassify in Import-Wizard).")
    print("3. Verify entity=Kai Bischoff (other_contact), posting=1800, no banking_account required.")


def main() -> int:
    parser = argparse.ArgumentParser(description="ATM cash withdrawal smoke + CSV audit")
    parser.add_argument("--csv-only", action="store_true", help="Skip DB golden cases")
    parser.add_argument("--skip-csv", action="store_true", help="Skip CSV audit")
    args = parser.parse_args()

    if not args.csv_only:
        with SessionLocal() as db:
            run_golden_cases(db)

    if not args.skip_csv:
        hits = audit_csv_files()
        print(f"\nCSV audit: {len(hits)} ATM-like outbound rows")
        for row in hits[:40]:
            print(
                f"  {row['date']}  {row['amount']:>10.2f}  {row['profile']:>3}  "
                f"{row['counterparty'][:40]:<40}  ({row['file']})"
            )
        if len(hits) > 40:
            print(f"  ... and {len(hits) - 40} more")

    print_ops_checklist()
    print("\nAll ATM smoke checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
