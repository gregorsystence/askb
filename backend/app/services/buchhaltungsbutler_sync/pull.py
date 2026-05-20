"""Pull payment and account status from BB receipts."""
from __future__ import annotations

from decimal import Decimal

from app.models.document_invoice import DocumentInvoice
from app.services.buchhaltungsbutler_sync.match import _parse_decimal
from app.services.buchhaltungsbutler_sync.types import DerivedStatus


def derive_status_from_receipt(
    receipt: dict,
    *,
    row: DocumentInvoice,
) -> DerivedStatus:
    derived = DerivedStatus()
    derived.bb_present = True
    derived.bb_external_id = str(receipt.get("id_by_customer") or "") or None

    amount = _parse_decimal(receipt.get("amount"))
    paid = _parse_decimal(receipt.get("amount_paid"))
    derived.bb_paid = bool(amount is not None and paid is not None and paid + Decimal("0.01") >= amount)

    remote_account = str(receipt.get("account") or "").strip() or None
    derived.bb_posting_account_remote = remote_account
    desired = str(row.bb_posting_account or "").strip() or None
    if remote_account:
        derived.bb_posting_account_set = not desired or remote_account == desired
    else:
        derived.bb_posting_account_set = False

    parts = []
    parts.append("In BB vorhanden")
    parts.append("bezahlt" if derived.bb_paid else "nicht bezahlt")
    if remote_account:
        parts.append(f"Konto {remote_account}")
    else:
        parts.append("kein Konto gesetzt")
    derived.summary_de = ", ".join(parts) + "."
    return derived
