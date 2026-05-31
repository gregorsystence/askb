"""Extract day/hour timesheet lines from OCR text (isolated helper).

Today line extraction only parses spreadsheet previews
(``timesheet_bool._extract_lines_from_spreadsheet_preview``). Scanned PDFs
(ASKB Stundennachweis, Tisoware Monatsuebersicht) carry the rows only in OCR
text, so this module derives structured day rows from raw OCR text.

Output line dicts use the same keys as ``DocumentTimesheetLine`` so the commit
path can persist them directly:
  datum, kommt_zeit, geht_zeit, abzug_pause, stunden_arbeitszeit,
  subunternehmer_name, raw_text, extraction_source, confidence
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any

from app.services.money_parse import parse_money_decimal

# Full date: 01.04.2026 / 1.4.26 / 01-04-2026 / 01/04/2026
_FULL_DATE = re.compile(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b")
# Tisoware day cell: "01.Mi" / "12.So"
_WEEKDAY_DAY = re.compile(r"\b\d{1,2}\.(?:Mo|Di|Mi|Do|Fr|Sa|So)\b", re.IGNORECASE)
# Time token (HH:MM or HH.MM), validated for range below.
_TIME = re.compile(r"\b(\d{1,2})[.:](\d{2})\b")
# Decimal hours in German notation: 10,00 / 4,50 (comma is the strong hours signal)
_HOURS_COMMA = re.compile(r"\b(\d{1,2}),(\d{2})\b")
# "Lastname, Firstname"
_NAME_COMMA = re.compile(r"\b([A-ZÄÖÜ][\wäöüß-]+),\s*([A-ZÄÖÜ][\wäöüß-]+)\b")
# Header/label tokens that look like "Lastname, Firstname" but are not workers.
_NAME_STOPLIST = {
    "name, vorname",
    "vorname, name",
    "ort, datum",
    "datum, ort",
    "ort, unterschrift",
    "datum, unterschrift",
}

_EXTRACTION_SOURCE = "ocr_text"
_CONFIDENCE = Decimal("0.50")


def _parse_full_date(token: str) -> str | None:
    parts = re.split(r"[./-]", token)
    if len(parts) != 3:
        return None
    dd, mm, yy = parts
    try:
        year = int(yy)
        if year < 100:
            year += 2000
        return date(year, int(mm), int(dd)).isoformat()
    except ValueError:
        return None


def _strip_dates(line: str) -> str:
    """Remove date / weekday-day spans so they are not mis-read as times/hours."""
    out = _FULL_DATE.sub(" ", line)
    out = _WEEKDAY_DAY.sub(" ", out)
    return out


def _times(stripped: str) -> list[str]:
    out: list[str] = []
    for m in _TIME.finditer(stripped):
        hh, mm = int(m.group(1)), int(m.group(2))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            out.append(f"{hh:02d}:{mm:02d}")
    return out


def _hours_candidate(stripped: str) -> str | None:
    """Netto worked hours: strongest signal is a comma-decimal within (0, 24]."""
    best: Decimal | None = None
    for m in _HOURS_COMMA.finditer(stripped):
        dec = parse_money_decimal(m.group(0))
        if dec is None:
            continue
        if Decimal("0") < dec <= Decimal("24") and (best is None or dec > best):
            best = dec
    if best is None:
        return None
    return str(best.quantize(Decimal("0.01")))


def extract_lines_from_text(text: str) -> list[dict[str, Any]]:
    blob = str(text or "")
    if not blob.strip():
        return []
    lines: list[dict[str, Any]] = []
    line_no = 0
    last_name: str | None = None
    for raw in blob.splitlines():
        line = raw.strip()
        if not line:
            continue

        name_match = _worker_name_in(line)
        if name_match:
            last_name = name_match

        date_match = _FULL_DATE.search(line)
        full_date = _parse_full_date(date_match.group(0)) if date_match else None
        weekday = _WEEKDAY_DAY.search(line)
        if not full_date and not weekday:
            continue

        stripped = _strip_dates(line)
        time_tokens = _times(stripped)
        hours = _hours_candidate(stripped)

        # A real data row needs a date/day plus times or comma-decimal hours.
        if not (time_tokens or hours):
            continue

        line_no += 1
        entry: dict[str, Any] = {
            "line_no": line_no,
            "extraction_source": _EXTRACTION_SOURCE,
            "confidence": str(_CONFIDENCE),
            "raw_text": line[:500],
        }
        if full_date:
            entry["datum"] = full_date
        if len(time_tokens) >= 1:
            entry["kommt_zeit"] = time_tokens[0]
        if len(time_tokens) >= 2:
            entry["geht_zeit"] = time_tokens[1]
        if hours:
            entry["stunden_arbeitszeit"] = hours
        if name_match:
            entry["subunternehmer_name"] = name_match
        elif last_name:
            entry["subunternehmer_name"] = last_name

        lines.append(entry)
    return lines


def _worker_name_in(line: str) -> str | None:
    m = _NAME_COMMA.search(line)
    if not m:
        return None
    name = f"{m.group(1)}, {m.group(2)}"
    if name.strip().lower() in _NAME_STOPLIST:
        return None
    return name


def collect_worker_names(text: str) -> list[str]:
    """Distinct 'Lastname, Firstname' worker names found in OCR text."""
    seen: list[str] = []
    for m in _NAME_COMMA.finditer(str(text or "")):
        name = f"{m.group(1)}, {m.group(2)}"
        if name.strip().lower() in _NAME_STOPLIST:
            continue
        if name not in seen:
            seen.append(name)
    return seen


__all__ = ["collect_worker_names", "extract_lines_from_text"]
