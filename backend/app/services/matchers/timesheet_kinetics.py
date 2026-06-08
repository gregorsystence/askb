"""Kinetics Germany GmbH Stundenerfassung extractor.

Handles the single-worker per-page Kinetics timesheet format:

    KINETICS GERMANY GMBH – Stundenerfassung
    Kunde: X - Fab
    Auftragsnummer: 6770114267
    Baustelle: Erfurt
    Baustelle seit: Kalenderwoche 22
    Name Monteur: Konrad Szuniewicz
    Personal-Nr.: NEMO 1082028

    Tabelle: Datum | Tag | Zeit kommt | Zeit geht | Std.gesamt | Pause | Arbeitszeit gesamt
    Summe:  30,00

Extracts header metadata, daily time rows and the total hours (Summe).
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

# Date patterns: 28.05.2026, 28.05.26, 28/05/2026
_DATE_ROW_RE = re.compile(
    r"(?P<day>\d{1,2})[./](?P<month>\d{1,2})[./](?P<year>\d{2,4})"
    r"(?:.*?(?P<tag>Mo|Di|Mi|Do|Fr|Sa|So))?"
    r"(?:.*?(?P<kommt>\d{1,2}[:.]\d{2}))?"
    r"(?:.*?(?P<geht>\d{1,2}[:.]\d{2}))?"
    r"(?:.*?(?P<std>\d{1,3}[.,]\d{2})\s*(?:Stunden?|h\b))?",
    re.IGNORECASE,
)

_TIME_RE = re.compile(r"\b(\d{1,2})[:\.](\d{2})\b")

# Summe / total hours — "Summe: 30,00" or "Summe 30,00" or standalone at end
_SUMME_RE = re.compile(r"\bSumme\s*[:\-]?\s*(\d{1,3}[.,]\d{2})\b", re.IGNORECASE)

# Arbeitszeit in header: "Arbeitszeit: 10,00 Stunden"
_ARBEITSZEIT_RE = re.compile(r"\bArbeitszeit\s*[:\-]?\s*(\d{1,3}[.,]\d{2})\s*Stunden?\b", re.IGNORECASE)

# Time-pair extraction for a line segment (picks first two HH:MM tokens)
_TIME_PAIR_RE = re.compile(r"(\d{1,2})[:\.](\d{2})")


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
            "date": self.date_str,
            "tag": self.tag,
            "zeit_kommt": self.zeit_kommt,
            "zeit_geht": self.zeit_geht,
            "std_gesamt": self.std_gesamt,
            "pause_hours": self.pause,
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


def _extract_table_lines(text: str) -> list[KineticsLine]:
    """Extract daily time entries from the table body."""
    lines: list[KineticsLine] = []
    # Split text into segments at date boundaries
    date_positions = [(m.start(), m) for m in re.finditer(
        r"\b(\d{1,2})[./](\d{1,2})[./](\d{2,4})\b", text
    )]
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
    is detected.
    """
    if not text or "kinetics" not in text.lower():
        return None

    result = KineticsResult()
    header = _extract_header(text)

    result.worker_name = header.get("name_monteur")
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
