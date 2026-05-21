"""Bank statement canonical filenames."""
from __future__ import annotations

import re
from datetime import date, datetime, UTC
from typing import Any

from app.services.order_file_storage import safe_order_token

_FILENAME_TOKEN_RE = re.compile(r"[^a-z0-9]+")


def _coerce_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    raw = str(value).strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def mandant_folder_name(company_name: str | None) -> str:
    return safe_order_token(company_name, "unbekannt")


def build_bank_statement_filename(
    *,
    period_start: Any,
    period_end: Any,
    bank_name: str | None,
    mandant_name: str | None,
    attachment_name: str | None = None,
) -> str:
    start = _coerce_date(period_start) or datetime.now(UTC).date()
    end = _coerce_date(period_end) or start
    period = f"{start.strftime('%Y%m%d')}-{end.strftime('%Y%m%d')}"
    bank_part = safe_order_token(bank_name, "bank")
    mandant_part = safe_order_token(mandant_name, "mandant")
    ext = ".pdf"
    if attachment_name and "." in str(attachment_name):
        suffix = str(attachment_name).rsplit(".", 1)[-1].lower()
        if suffix and len(suffix) <= 8:
            ext = f".{suffix}"
    return f"{period}_{bank_part}_{mandant_part}{ext}"


__all__ = ["build_bank_statement_filename", "mandant_folder_name"]
