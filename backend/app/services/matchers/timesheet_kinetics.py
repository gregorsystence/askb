"""Kinetics Germany GmbH Stundenerfassung extractor.

Handles the single-worker per-page Kinetics timesheet format in two variants:

Variant A — column-grid (Mo–Fr dates as column headers):

    Datum    04.05  05.05  06.05  07.05  08.05
    Tag      Mo     Di     Mi     Do     Fr
    kommt    07:00  07:00  07:00  07:00  07:00
    geht     18:00  18:00  18:00  18:00  18:00
    Std.     11,00  11,00  11,00  11,00   5,50
    Pause     1:00   1:00   1:00   1:00   0:30
    Arb.     10,00  10,00  10,00  10,00   5,00
    Summe    45,00

Variant B — row-per-date (each date starts a new row):

    28.05.2026  Mo  07:00  18:00  11,00  1:00  10,00

Both variants share the same header block (Kunde, Auftragsnummer, Baustelle,
Name Monteur, …) and the same Summe/total extraction.
All results are stored in ``notes`` (JSONB) plus dedicated fields so
the frontend form can display them without a DB schema migration.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

# ---------------------------------------------------------------------------
# Header patterns
# ---------------------------------------------------------------------------

_LABEL_RE = re.compile(
    r"(?:^|\n|\r|(?<=\s))"
    r"(?P<label>Kunde|Auftragsnummer|Baustelle\s*seit|Baustelle|"
    r"Name\s+Monteur|Personal[-\s]?Nr\.?|Arbeitszeit|Datum|Reparatur)"
    r"\s*[:\-–]\s*(?P<value>[^\n\r]+)",
    re.IGNORECASE,
)

_KW_RE = re.compile(r"Kalender[-\s]?woche\s+(\d{1,2})", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(20\d{2})\b")

# ---------------------------------------------------------------------------
# Table / row patterns
# ---------------------------------------------------------------------------

# Full date: 28.05.2026, 28.05.26, 28/05/2026
_FULL_DATE_RE = re.compile(r"\b(\d{1,2})[./](\d{1,2})[./](\d{2,4})\b")

# Short date: 28.05 or 28/05 (no year) — used as column headers in grid format
_SHORT_DATE_RE = re.compile(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b")

# Weekday tokens
_WEEKDAY_TOKEN_RE = re.compile(r"\b(Mo|Di|Mi|Do|Fr|Sa|So)\b", re.IGNORECASE)

_TIME_RE = re.compile(r"\b(\d{1,2})[:\.](\d{2})\b")

# Summe / total hours — "Summe: 30,00" or "Summe 30,00" or standalone at end
_SUMME_RE = re.compile(r"\bSumme\s*[:\-]?\s*(\d{1,3}[.,]\d{2})\b", re.IGNORECASE)

# Arbeitszeit in header: "Arbeitszeit: 10,00 Stunden"
_ARBEITSZEIT_RE = re.compile(r"\bArbeitszeit\s*[:\-]?\s*(\d{1,3}[.,]\d{2})\s*Stunden?\b", re.IGNORECASE)

# Time-pair extraction for a line segment (picks first two HH:MM tokens)
_TIME_PAIR_RE = re.compile(r"(\d{1,2})[:\.](\d{2})")

# Anchors that identify Kinetics documents (extended beyond just "kinetics")
_KINETICS_ANCHORS = frozenset(["kinetics", "stundenerfassung", "name monteur", "auftragsnummer"])


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class KineticsLine:
    date_str: str
    tag: str | None = None
    zeit_kommt: str | None = None
    zeit_geht: str | None = None
    std_gesamt: float | None = None
    pause: float | None = None
    arbeitszeit: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "datum": self.date_str,
            "tag": self.tag,
            "kommt_zeit": self.zeit_kommt,
            "geht_zeit": self.zeit_geht,
            "std_gesamt": self.std_gesamt,
            "abzug_pause": self.pause,
            "stunden_arbeitszeit": self.arbeitszeit,
        }


@dataclass
class KineticsResult:
    worker_name: str | None = None
    personal_nr: str | None = None
    kunde: str | None = None
    auftragsnummer: str | None = None
    baustelle: str | None = None
    period_kw: int | None = None
    period_year: int | None = None
    period_label: str | None = None
    period_start: str | None = None
    period_end: str | None = None
    total_hours: float | None = None
    lines: list[KineticsLine] = field(default_factory=list)
    notes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "worker_name": self.worker_name,
            "personal_nr": self.personal_nr,
            "kunde": self.kunde,
            "auftragsnummer": self.auftragsnummer,
            "baustelle": self.baustelle,
            "period_kw": self.period_kw,
            "period_year": self.period_year,
            "period_label": self.period_label,
            "period_start": self.period_start,
            "period_end": self.period_end,
            "total_hours": self.total_hours,
            "lines": [ln.to_dict() for ln in self.lines],
            "notes": self.notes,
        }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_float(raw: str | None) -> float | None:
    if not raw:
        return None
    cleaned = str(raw).strip().replace(",", ".").replace(" ", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _kw_to_date_range(kw: int, year: int) -> tuple[str, str]:
    """Return ISO week Monday..Sunday for a given ISO week/year pair."""
    try:
        monday = date.fromisocalendar(year, kw, 1)
        sunday = monday + timedelta(days=6)
        return monday.isoformat(), sunday.isoformat()
    except (ValueError, AttributeError):
        return f"{year}-W{kw:02d}-1", f"{year}-W{kw:02d}-7"


def _extract_header(text: str) -> dict[str, str]:
    """Extract label:value pairs from the Kinetics header section."""
    result: dict[str, str] = {}
    for m in _LABEL_RE.finditer(text):
        label = re.sub(r"\s+", " ", m.group("label").strip()).lower()
        value = m.group("value").strip()
        # Normalise label variants
        if "name" in label and "monteur" in label:
            label = "name_monteur"
        elif "personal" in label:
            label = "personal_nr"
        elif "baustelle seit" in label or "baustelle_seit" in label:
            label = "baustelle_seit"
        elif "baustelle" in label:
            label = "baustelle"
        elif "auftragsnummer" in label:
            label = "auftragsnummer"
        elif "kunde" in label:
            label = "kunde"
        elif "arbeitszeit" in label:
            label = "arbeitszeit"
        result.setdefault(label, value)
    return result


def _extract_column_grid(text: str, year_hint: int | None = None) -> list[KineticsLine]:
    """Parse the column-grid Kinetics variant where dates are column headers.

    Detects a line with ≥2 date tokens (DD.MM or DD.MM.YYYY), treats each as
    a column, then maps subsequent label rows (kommt/geht/Pause/Std/Arbeitszeit)
    to per-column values.
    """
    text_lines = text.splitlines()

    # --- Find the date-header row (≥2 date tokens on one line) ---
    header_idx: int | None = None
    for i, line in enumerate(text_lines):
        hits = _SHORT_DATE_RE.findall(line)
        if len(hits) >= 2:
            header_idx = i
            break

    if header_idx is None:
        return []

    header_line = text_lines[header_idx]
    date_matches = list(_SHORT_DATE_RE.finditer(header_line))
    n_cols = len(date_matches)

    # --- Resolve year for bare DD.MM tokens ---
    if year_hint is None:
        ym = _YEAR_RE.search(text)
        if ym:
            year_hint = int(ym.group(1))
        else:
            import datetime as _dt
            year_hint = _dt.date.today().year

    date_strings: list[str] = []
    for m in date_matches:
        day = int(m.group(1))
        month = int(m.group(2))
        raw_year = m.group(3)
        if raw_year:
            yr = int(raw_year)
            yr = yr + 2000 if yr < 100 else yr
        else:
            yr = year_hint
        try:
            date_strings.append(date(yr, month, day).isoformat())
        except ValueError:
            date_strings.append(f"{yr}-{month:02d}-{day:02d}")

    # Column left-edge positions derived from where each date token starts
    col_starts = [m.start() for m in date_matches]

    def _row_values(line: str) -> list[str]:
        """Slice a text line into per-column cells by col_starts positions."""
        vals: list[str] = []
        for j, start in enumerate(col_starts):
            end = col_starts[j + 1] if j + 1 < n_cols else len(line)
            vals.append(line[start:end].strip() if start < len(line) else "")
        return vals

    def _hhmm_to_decimal(val: str) -> float | None:
        t = _TIME_PAIR_RE.findall(val)
        if t:
            h, m = int(t[0][0]), int(t[0][1])
            return round(h + m / 60, 2)
        return _parse_float(val)

    # Per-column accumulators
    tags: list[str | None] = [None] * n_cols
    kommt_vals: list[str | None] = [None] * n_cols
    geht_vals: list[str | None] = [None] * n_cols
    std_vals: list[float | None] = [None] * n_cols
    pause_vals: list[float | None] = [None] * n_cols
    arbeitszeit_vals: list[float | None] = [None] * n_cols

    scan_from = header_idx + 1

    # Optional Tag (weekday) row immediately after header
    if scan_from < len(text_lines):
        tag_line = text_lines[scan_from]
        wday_hits = list(_WEEKDAY_TOKEN_RE.finditer(tag_line))
        if len(wday_hits) >= 2:
            for j, wm in enumerate(wday_hits[:n_cols]):
                tags[j] = wm.group(1).capitalize()
            scan_from += 1

    # Scan label rows until Summe or end
    for line in text_lines[scan_from:]:
        stripped = line.strip()
        if not stripped:
            continue
        low = stripped.lower()
        if low.startswith("summe"):
            break

        # Label is the text before the first column start
        label_end = col_starts[0] if col_starts[0] <= len(line) else len(line)
        label = line[:label_end].lower().strip()
        vals = _row_values(line)

        if "kommt" in label:
            for j, v in enumerate(vals[:n_cols]):
                if v and kommt_vals[j] is None:
                    t = _TIME_PAIR_RE.findall(v)
                    if t:
                        kommt_vals[j] = f"{int(t[0][0]):02d}:{t[0][1]}"
        elif "geht" in label:
            for j, v in enumerate(vals[:n_cols]):
                if v and geht_vals[j] is None:
                    t = _TIME_PAIR_RE.findall(v)
                    if t:
                        geht_vals[j] = f"{int(t[0][0]):02d}:{t[0][1]}"
        elif "pause" in label:
            for j, v in enumerate(vals[:n_cols]):
                if v and pause_vals[j] is None:
                    pause_vals[j] = _hhmm_to_decimal(v)
        elif "arbeitszeit" in label or label.startswith("arb"):
            for j, v in enumerate(vals[:n_cols]):
                if v and arbeitszeit_vals[j] is None:
                    arbeitszeit_vals[j] = _parse_float(v)
        elif "std" in label or "gesamt" in label:
            for j, v in enumerate(vals[:n_cols]):
                if v and std_vals[j] is None:
                    std_vals[j] = _parse_float(v)

    result: list[KineticsLine] = []
    for j, date_str in enumerate(date_strings):
        if not any([kommt_vals[j], geht_vals[j], std_vals[j], arbeitszeit_vals[j]]):
            continue
        result.append(KineticsLine(
            date_str=date_str,
            tag=tags[j],
            zeit_kommt=kommt_vals[j],
            zeit_geht=geht_vals[j],
            std_gesamt=std_vals[j],
            pause=pause_vals[j],
            arbeitszeit=arbeitszeit_vals[j],
        ))
    return result


def _extract_table_lines(text: str) -> list[KineticsLine]:
    """Extract daily time entries; tries column-grid first, then row-per-date."""
    # Try the Mo–Fr column-grid format first (most common Kinetics layout)
    grid_lines = _extract_column_grid(text)
    if grid_lines:
        return grid_lines

    # Fall back to the classic row-per-date format
    lines: list[KineticsLine] = []
    # Split text into segments at date boundaries
    date_positions = [(m.start(), m) for m in _FULL_DATE_RE.finditer(text)]
    if not date_positions:
        return lines
    for i, (pos, dm) in enumerate(date_positions):
        end_pos = date_positions[i + 1][0] if i + 1 < len(date_positions) else len(text)
        segment = text[pos:end_pos]
        day = int(dm.group(1))
        month = int(dm.group(2))
        year_raw = int(dm.group(3))
        year = year_raw + 2000 if year_raw < 100 else year_raw
        try:
            d = date(year, month, day)
            date_str = d.isoformat()
        except ValueError:
            date_str = f"{year_raw:04d}-{month:02d}-{day:02d}"

        # Weekday tag
        tag_m = re.search(r"\b(Mo|Di|Mi|Do|Fr|Sa|So)\b", segment, re.IGNORECASE)
        tag = tag_m.group(1).capitalize() if tag_m else None

        # Time tokens (first two are kommt/geht)
        times = _TIME_PAIR_RE.findall(segment)
        zeit_kommt = f"{int(times[0][0]):02d}:{times[0][1]}" if len(times) >= 1 else None
        zeit_geht = f"{int(times[1][0]):02d}:{times[1][1]}" if len(times) >= 2 else None

        # Hour values: look for decimal/comma numbers
        hour_vals = re.findall(r"\b(\d{1,3}[.,]\d{2})\b", segment)
        std_gesamt: float | None = None
        pause: float | None = None
        arbeitszeit: float | None = None
        if len(hour_vals) >= 1:
            std_gesamt = _parse_float(hour_vals[-1])
        if len(hour_vals) >= 2:
            arbeitszeit = _parse_float(hour_vals[-1])
            std_gesamt = _parse_float(hour_vals[-2])
        if len(hour_vals) >= 3:
            pause = _parse_float(hour_vals[-2])
            std_gesamt = _parse_float(hour_vals[-3])

        lines.append(KineticsLine(
            date_str=date_str,
            tag=tag,
            zeit_kommt=zeit_kommt,
            zeit_geht=zeit_geht,
            std_gesamt=std_gesamt,
            pause=pause,
            arbeitszeit=arbeitszeit,
        ))
    return lines


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def extract_kinetics(text: str) -> KineticsResult | None:
    """Parse a Kinetics Germany GmbH Stundenerfassung page.

    Returns a :class:`KineticsResult` or ``None`` when no Kinetics content
    is detected.  Recognition is anchored by any of ``_KINETICS_ANCHORS`` so
    that documents whose OCR text omits the brand name but carries structural
    markers (Stundenerfassung, Name Monteur, …) are still handled.
    """
    if not text:
        return None
    low = text.lower()
    if not any(a in low for a in _KINETICS_ANCHORS):
        return None

    result = KineticsResult()
    header = _extract_header(text)

    result.worker_name = header.get("name_monteur")
    if result.worker_name:
        result.worker_name = re.sub(
            r'\s+Personal[-\s]?Nr\.?\s*$', '', result.worker_name, flags=re.IGNORECASE
        ).strip() or None
    result.personal_nr = header.get("personal_nr")
    result.kunde = header.get("kunde")
    result.auftragsnummer = header.get("auftragsnummer")
    result.baustelle = header.get("baustelle")

    # --- Period from KW header ---
    baustelle_seit = header.get("baustelle_seit", "")
    kw_m = _KW_RE.search(baustelle_seit) or _KW_RE.search(text)
    year_m = _YEAR_RE.search(text)
    if kw_m:
        result.period_kw = int(kw_m.group(1))
    if year_m:
        result.period_year = int(year_m.group(1))
    else:
        import datetime as _dt
        result.period_year = _dt.date.today().year

    if result.period_kw and result.period_year:
        result.period_label = f"KW {result.period_kw:02d} / {result.period_year}"
        result.period_start, result.period_end = _kw_to_date_range(result.period_kw, result.period_year)

    # --- Total hours ---
    summe_m = _SUMME_RE.search(text)
    if summe_m:
        result.total_hours = _parse_float(summe_m.group(1))
    if not result.total_hours:
        az_m = _ARBEITSZEIT_RE.search(text)
        if az_m:
            result.total_hours = _parse_float(az_m.group(1))

    # --- Table lines ---
    result.lines = _extract_table_lines(text)

    # --- notes JSONB (fields without dedicated DB columns) ---
    result.notes = {
        k: v
        for k, v in {
            "kunde": result.kunde,
            "auftragsnummer": result.auftragsnummer,
            "personal_nr": result.personal_nr,
            "period_kw": result.period_kw,
            "baustelle": result.baustelle,
        }.items()
        if v is not None
    }

    return result
