"""Validate posting accounts against BB accounts/get."""
from __future__ import annotations

from app.services.buchhaltungsbutler import BuchhaltungsButlerClient
from app.services.buchhaltungsbutler_sync.types import DerivedStatus


def validate_posting_account(
    client: BuchhaltungsButlerClient,
    *,
    account_number: str | None,
) -> tuple[dict, DerivedStatus]:
    response = client.request("POST", "accounts/get", data={})
    accounts = list(response.get("data") or [])
    numbers = {str(item.get("postingaccount_number") or "").strip() for item in accounts}
    numbers.discard("")
    desired = str(account_number or "").strip()
    derived = DerivedStatus()
    if not desired:
        derived.summary_de = "Kein Buchungskonto in ASKB gesetzt."
        return response, derived
    if desired in numbers:
        names = {
            str(item.get("postingaccount_number") or "").strip(): str(item.get("name") or "").strip()
            for item in accounts
        }
        derived.summary_de = f"Konto {desired} ({names.get(desired) or '—'}) ist in BB vorhanden."
    else:
        derived.summary_de = f"Konto {desired} wurde in BB nicht gefunden."
    return response, derived
