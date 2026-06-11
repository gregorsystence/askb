"""BB → payments_to_classify sync."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.finanzen import PaymentToClassify, PaymentsImportState
from app.services.buchhaltungsbutler import BuchhaltungsButlerClient

SOURCE = "buchhaltungsbutler"
ENDPOINT = "transactions/get"
PAGE_LIMIT = 500
MIN_SYNC_DATE = "2025-01-01"

# BB account field candidates (for future use when BB returns account info).
_BB_ACCOUNT_FIELDS = ("account", "postingaccount_number", "posting_account", "account_number")


def _parse_date(value: Any):
    if not value:
        return None
    if isinstance(value, str):
        return value[:10]
    return str(value)[:10]


def _parse_amount(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value).replace(",", "."))
    except Exception:  # noqa: BLE001
        return None


def _extract_bb_account(raw: dict) -> str | None:
    """Extract the BB posting-account identifier from a transaction row (if present)."""
    for field in _BB_ACCOUNT_FIELDS:
        val = str(raw.get(field) or "").strip()
        if val:
            return val
    return None


def _normalize_row(
    raw: dict,
    *,
    batch_id: str,
    bb_own_account: str | None = None,
    bb_own_iban: str | None = None,
) -> dict:
    ext_id = str(raw.get("id_by_customer") or raw.get("id") or raw.get("transaction_id") or "")
    if not ext_id:
        raise ValueError("missing_bb_external_id")
    amount = _parse_amount(raw.get("amount"))
    direction = str(raw.get("direction") or "").lower() or None
    if not direction and amount is not None:
        direction = "inbound" if amount >= 0 else "outbound"

    payload = dict(raw)
    if bb_own_account:
        payload["bb_own_account"] = bb_own_account
    if bb_own_iban:
        payload["bb_own_iban"] = bb_own_iban

    return {
        "bb_external_id": ext_id[:128],
        "booking_date": _parse_date(raw.get("booking_date") or raw.get("date")),
        "value_date": _parse_date(raw.get("value_date")),
        "amount": abs(amount) if amount is not None else None,
        "currency": str(raw.get("currency") or "EUR")[:8],
        "direction": direction,
        "counterparty_name": (
            raw.get("counterparty_name")
            or raw.get("to_from")
            or raw.get("counterparty")
            or raw.get("name")
            or None
        ),
        "counterparty_iban": (raw.get("counterparty_iban") or raw.get("iban") or None),
        "counterparty_bic": (raw.get("counterparty_bic") or raw.get("bic") or None),
        "purpose": (raw.get("purpose") or raw.get("reference") or raw.get("description") or None),
        "raw_payload": payload,
        "import_batch_id": batch_id,
        "status": "pending",
    }


def _fetch_transactions(client: BuchhaltungsButlerClient, *, date_from: str, date_to: str) -> list[dict]:
    """Fetch all BB bank transactions for date range (paginated via offset).

    Payments importer uses transactions/get only — never receipts/get (invoices).
    """
    all_rows: list[dict] = []
    offset = 0
    while True:
        resp = client.request(
            "POST",
            ENDPOINT,
            data={
                "date_from": date_from,
                "date_to": date_to,
                "limit": str(PAGE_LIMIT),
                "offset": str(offset),
            },
        )
        rows = resp.get("data") or []
        if not isinstance(rows, list) or not rows:
            break
        all_rows.extend(rows)
        if len(rows) < PAGE_LIMIT:
            break
        offset += PAGE_LIMIT
    return all_rows


def sync_payments_from_bb(
    db: Session,
    *,
    dry_run: bool = False,
    date_from: str | None = None,
    full_backfill: bool = False,
) -> dict:
    state = db.execute(select(PaymentsImportState).where(PaymentsImportState.source == SOURCE)).scalar_one_or_none()
    if not state:
        state = PaymentsImportState(source=SOURCE)
        db.add(state)
        db.flush()

    now = datetime.now(UTC)
    if state.lock_until and state.lock_until > now:
        return {"skipped": True, "reason": "locked", "lock_until": state.lock_until.isoformat()}

    state.lock_until = now + timedelta(minutes=5)
    db.commit()

    batch_id = now.strftime("%Y%m%d%H%M%S")
    date_to = now.date().isoformat()
    if date_from:
        sync_from = date_from[:10]
    elif full_backfill or not state.last_synced_at:
        sync_from = MIN_SYNC_DATE
    elif state.last_synced_at:
        # Delta: overlap 1 day for late postings
        sync_from = (state.last_synced_at.date() - timedelta(days=1)).isoformat()
    else:
        sync_from = MIN_SYNC_DATE
    sync_from = max(sync_from, MIN_SYNC_DATE)

    settings = get_settings()
    account_filter = (settings.buchhaltungsbutler_payment_account or "").strip() or None
    own_iban = (settings.buchhaltungsbutler_payment_own_iban or "").strip() or None

    inserted = 0
    skipped = 0
    filtered_account = 0
    seen = 0
    error = None
    endpoint = ENDPOINT
    try:
        client = BuchhaltungsButlerClient()
        rows = _fetch_transactions(client, date_from=sync_from, date_to=date_to)
        seen = len(rows)
        known_ids = set(
            db.execute(select(PaymentToClassify.bb_external_id)).scalars().all()
        )
        for raw in rows:
            bb_acct = _extract_bb_account(raw)
            # If BB supplies an account field AND a filter is configured, skip non-matches.
            if account_filter and bb_acct and bb_acct != account_filter:
                filtered_account += 1
                continue
            # Resolve own-account: prefer BB payload, then config.
            effective_own_account = bb_acct or account_filter
            effective_own_iban = str(
                raw.get("own_iban") or raw.get("bank_account_iban") or ""
            ).strip() or own_iban
            try:
                norm = _normalize_row(
                    raw,
                    batch_id=batch_id,
                    bb_own_account=effective_own_account,
                    bb_own_iban=effective_own_iban,
                )
            except ValueError:
                skipped += 1
                continue
            if norm["bb_external_id"] in known_ids:
                skipped += 1
                continue
            if dry_run:
                inserted += 1
                known_ids.add(norm["bb_external_id"])
                continue
            db.add(PaymentToClassify(**norm))
            known_ids.add(norm["bb_external_id"])
            inserted += 1
        if not dry_run:
            state.last_synced_at = now
            state.last_success_at = now
            state.last_error = None
            state.meta = {
                "endpoint": endpoint,
                "last_batch_id": batch_id,
                "last_seen": seen,
                "last_inserted": inserted,
                "min_sync_date": MIN_SYNC_DATE,
                "account_filter": account_filter,
                "own_iban": own_iban,
                "filtered_account": filtered_account,
                "historical_from": sync_from if full_backfill or sync_from == MIN_SYNC_DATE else (state.meta or {}).get("historical_from"),
            }
            db.commit()
    except Exception as exc:  # noqa: BLE001
        error = str(exc)[:1000]
        state.last_error = error
        db.commit()
    finally:
        state.lock_until = None
        db.commit()

    bb_reachable = error is None
    interpretation = _sync_interpretation(seen=seen, inserted=inserted, skipped=skipped, error=error)
    return {
        "dry_run": dry_run,
        "endpoint": endpoint,
        "batch_id": batch_id,
        "date_from": sync_from,
        "date_to": date_to,
        "seen": seen,
        "inserted": inserted,
        "skipped": skipped,
        "filtered_account": filtered_account,
        "already_in_db": skipped,
        "account_filter": account_filter,
        "own_iban": own_iban,
        "bb_reachable": bb_reachable,
        "interpretation": interpretation,
        "error": error,
    }


def _sync_interpretation(*, seen: int, inserted: int, skipped: int, error: str | None) -> str:
    if error:
        return "error"
    if seen == 0:
        return "empty_window"
    if inserted == 0 and skipped > 0:
        return "all_known"
    if inserted > 0:
        return "new_rows"
    return "unknown"
