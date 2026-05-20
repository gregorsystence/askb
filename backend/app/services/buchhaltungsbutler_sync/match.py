"""BB receipt matching helpers."""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.services.buchhaltungsbutler import BuchhaltungsButlerClient, BuchhaltungsButlerError
from app.services.buchhaltungsbutler_sync.types import DerivedStatus


def _normalize_name(value: str | None) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().casefold())


def _parse_decimal(value: Any) -> Decimal | None:
    text = str(value or "").strip().replace(",", ".")
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _parse_date(value: Any) -> date | None:
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    return None


def _name_matches(counterparty: str | None, sender_company: str | None, sender_name: str | None) -> bool:
    cp = _normalize_name(counterparty)
    if not cp:
        return True
    candidates = {_normalize_name(sender_company), _normalize_name(sender_name)}
    candidates.discard("")
    if not candidates:
        return True
    return any(cp in cand or cand in cp for cand in candidates)


def _amount_matches(remote_amount: Any, gross: Decimal | None, euro: Decimal | None) -> bool:
    remote = _parse_decimal(remote_amount)
    local = gross if gross is not None else euro
    if remote is None or local is None:
        return True
    return abs(remote - local) <= Decimal("0.01")


def _date_matches(remote_date: Any, invoice_date: date | None) -> bool:
    remote = _parse_date(remote_date)
    if remote is None or invoice_date is None:
        return True
    return abs((remote - invoice_date).days) <= 1


def fetch_inbound_receipts(
    client: BuchhaltungsButlerClient,
    *,
    invoicenumber: str | None = None,
    limit: int = 10,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    params: dict[str, Any] = {"list_direction": "inbound", "limit": max(1, min(limit, 50))}
    if invoicenumber:
        params["invoicenumber"] = invoicenumber
    response = client.request("POST", "receipts/get", data=params)
    rows = list(response.get("data") or [])
    return response, rows


def score_receipt_match(
    receipt: dict[str, Any],
    *,
    sender_company: str | None,
    sender_name: str | None,
    value_gross_euro: Decimal | None,
    value_euro: Decimal | None,
    invoice_date: date | None,
) -> str:
    name_ok = _name_matches(receipt.get("counterparty"), sender_company, sender_name)
    amount_ok = _amount_matches(receipt.get("amount"), value_gross_euro, value_euro)
    date_ok = _date_matches(receipt.get("date"), invoice_date)
    if name_ok and amount_ok and date_ok:
        return "exact"
    if name_ok or amount_ok or date_ok:
        return "fuzzy"
    return "fuzzy"


def derive_from_receipts(
    rows: list[dict[str, Any]],
    *,
    sender_company: str | None,
    sender_name: str | None,
    value_gross_euro: Decimal | None,
    value_euro: Decimal | None,
    invoice_date: date | None,
) -> DerivedStatus:
    derived = DerivedStatus(matches=rows)
    if not rows:
        derived.bb_present = False
        derived.bb_match_confidence = "none"
        derived.summary_de = "Kein Treffer in BuchhaltungsButler."
        return derived

    if len(rows) > 1:
        derived.bb_present = True
        derived.bb_match_confidence = "conflict"
        derived.summary_de = f"{len(rows)} Treffer in BB — manuelle Auswahl nötig."
        return derived

    receipt = rows[0]
    confidence = score_receipt_match(
        receipt,
        sender_company=sender_company,
        sender_name=sender_name,
        value_gross_euro=value_gross_euro,
        value_euro=value_euro,
        invoice_date=invoice_date,
    )
    derived.bb_present = True
    derived.bb_match_confidence = confidence
    derived.bb_external_id = str(receipt.get("id_by_customer") or "") or None
    derived.summary_de = (
        f"1 Treffer in BB ({confidence}): {receipt.get('invoicenumber') or receipt.get('filename') or '—'}"
    )
    return derived


def parse_bb_error(exc: BuchhaltungsButlerError) -> dict[str, Any]:
    text = str(exc)
    import json

    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            payload = json.loads(text[start : end + 1])
            return {
                "code": payload.get("error_code"),
                "message": payload.get("message") or text,
            }
        except json.JSONDecodeError:
            pass
    return {"code": None, "message": text}
