"""Deterministic Tisoware Monatsübersicht extractor — format-agnostic.

Parses the full text of a Tisoware-generated PDF and returns a list of
:class:`TisowarzEmployee` records — one per subcontractor found in the
document.

Two layout variants are supported transparently:

Format A — scanned / multi-line OCR (ASKB_Mai26.pdf)::

    HORBACZ Personalnr.: : 67769314 April 2026
    PRZEMYSLAW Kostenstelle: : 99902-S Sub Dresden
    01.Mi 07:00(06:53) 18:00 1:00 10:00 ... 8:00 10:00 2:00   ← one day per line

Format B — PDF text-layer / single-line (Grzeskow_Mai_2026.pdf)::

    GRZESKOWPersonalnr.: : 67769299{Mai}{2026}GRACJANKostenstelle: : 99902-S ...
    04.Mo 07:00 (06:52) 18:00 (18:01) 1:00 10:00 ... 8:00 10:00 2:00 05.Di ...
    ↑ all days inline on one long line, actual-clock readings in separate parens

Key design choices
------------------
* No ``^`` / ``re.MULTILINE`` anchors — all patterns use mid-string ``search``
  / ``finditer`` so they match regardless of whether text is multi- or
  single-line.
* Day-row segmentation: ``finditer`` over ``DD.WD`` boundary tokens, slicing
  the text between consecutive tokens.  Actual-clock parentheticals
  ``(HH:MM)`` are stripped before time extraction so they do not corrupt
  column index mapping.
* Column mapping (Tisoware row header):
  Tag | Anmeldung | Abmeldung | Pause | Zeit | Kost | Projekt | … | Soll | **Ist** | UStd
  After stripping actual-clock notations, index 0=Anmeldung, 1=Abmeldung,
  2=Pause, 3=Zeit, 4=Soll, **5=Ist** (net worked hours stored as
  ``stunden_arbeitszeit``).  Fallback: index 3 (Zeit) when fewer tokens.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# ---------------------------------------------------------------------------
# Regex patterns
# ---------------------------------------------------------------------------

# Employee header — matches anywhere in the text (no ^ anchor).
# Handles both:
#   "HORBACZ Personalnr.: : 67769314 April 2026"  (space before Personalnr)
#   "GRZESKOWPersonalnr.: : 67769299{Mai}{2026}"   (no space, month/year in {})
# Optional 1-2 digit OCR noise before actual number (e.g. "1 67769045").
_PERSONALNR_RE = re.compile(
    r"([A-ZÄÖÜ]{2,})\s*Personalnr(?:ummer)?\.?[:\s.]+(?:\d{1,2}\s+)?(\d{5,})\s*\{?(\w+)\}?\s*\{?(\d{4})\}?",
    re.IGNORECASE,
)

# Kostenstelle — matches anywhere; firstname may be glued to "Kostenstelle" (no space).
# Stop before "Personengrp." to avoid greedily consuming the next field.
_KOSTENSTELLE_RE = re.compile(
    r"([A-ZÄÖÜ]{2,})\s*Kostenstelle:?\s*:?\s*(.+?)(?=Personengrp\.|$|\n)",
    re.IGNORECASE | re.DOTALL,
)

# Day-boundary token: "01.Mi" / "08.Fr" etc.  Used by finditer to segment cells.
_DAY_TOKEN = re.compile(r"(\d{1,2})\.(Mo|Di|Mi|Do|Fr|Sa|So)", re.IGNORECASE)

# Actual-clock readings in parentheses — stripped before time extraction.
# Format A: "07:00(06:53)"  →  (?<=\d{2})\(\d+:\d{2}\)
# Format B: "07:00 (06:52)" →  \s*\(\d+:\d{2}\)
# One pattern covers both:
_ACTUAL_CLOCK = re.compile(r"\s*\(\d{1,2}:\d{2}\)")

# Time token HH:MM — validates hour and minute ranges.
_TIME_TOKEN = re.compile(r"(\d{1,2}):(\d{2})")

# Summary footer — separator may be absent in text-layer output
_BRUTTOSOLLZEIT = re.compile(r"Bruttosollzeit\s*[:\>]?\s*(\d+:\d+)", re.IGNORECASE)
_ISTZEIT = re.compile(r"Istzeit\s*[:\>]?\s*(\d+:\d+)", re.IGNORECASE)
# "Saldo", "Zeitsaldo", or "Zeitsaldo" (OCR / text-layer variation)
_SALDO = re.compile(r"(?:Zeit)?[Ss]aldo\s*[:\>]?\s*([+\-]?\d+:\d+)", re.IGNORECASE)

# German month name → number
_MONTH_MAP: dict[str, int] = {
    "januar": 1,
    "februar": 2,
    "märz": 3,
    "april": 4,
    "mai": 5,
    "juni": 6,
    "juli": 7,
    "august": 8,
    "september": 9,
    "oktober": 10,
    "november": 11,
    "dezember": 12,
}


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class TisowaareTotals:
    bruttosollzeit: str | None = None
    istzeit: str | None = None
    saldo: str | None = None


@dataclass
class TisowarzEmployee:
    personalnr: str
    surname: str
    firstname: str
    worker_name: str  # "SURNAME FIRSTNAME"
    period_month: int | None
    period_year: int | None
    period_label: str  # e.g. "Mai 2026"
    kostenstelle: str | None
    lines: list[dict[str, Any]] = field(default_factory=list)
    totals: TisowaareTotals = field(default_factory=TisowaareTotals)

    # Filled by the wire-matcher step (timesheet_bool)
    worker_matches: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "personalnr": self.personalnr,
            "surname": self.surname,
            "firstname": self.firstname,
            "worker_name": self.worker_name,
            "period_month": self.period_month,
            "period_year": self.period_year,
            "period_label": self.period_label,
            "kostenstelle": self.kostenstelle,
            "lines": self.lines,
            "totals": {
                "bruttosollzeit": self.totals.bruttosollzeit,
                "istzeit": self.totals.istzeit,
                "saldo": self.totals.saldo,
            },
            "worker_matches": self.worker_matches,
        }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _normalize_personalnr(raw: str) -> str:
    """Strip single-digit OCR-noise from the start of a Personalnr.

    Tesseract sometimes merges a misread colon/separator into the first digit
    of the Personalnr (e.g. reads '167769139' instead of '67769139').
    """
    if len(raw) == 9 and raw[0] == "1":
        candidate = raw[1:]
        if candidate[:2] in ("67", "68", "76", "77"):
            return candidate
    return raw


def _month_number(name: str) -> int | None:
    return _MONTH_MAP.get(name.strip().lower())


def _extract_valid_times(cell_text: str) -> list[str]:
    """Return validated HH:MM strings from a day-cell after stripping actual-clock parens."""
    cleaned = _ACTUAL_CLOCK.sub("", cell_text)
    result: list[str] = []
    for m in _TIME_TOKEN.finditer(cleaned):
        hh, mm = int(m.group(1)), int(m.group(2))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            result.append(f"{hh:02d}:{mm:02d}")
    return result


# ---------------------------------------------------------------------------
# Day-row extraction — boundary-segmentation approach
# ---------------------------------------------------------------------------


def _extract_day_lines(block_text: str) -> list[dict[str, Any]]:
    """Parse all day rows and return structured dicts.

    Works for both multi-line (Format A) and single-line (Format B) text by
    segmenting on ``DD.WD`` boundary tokens rather than relying on newlines.

    Tisoware column order (after stripping actual-clock parens):
      0=Anmeldung, 1=Abmeldung, 2=Pause, 3=Zeit, 4=Soll, 5=Ist, 6=UStd
    We store index 5 (Ist / net worked hours) as ``stunden_arbeitszeit``;
    fall back to index 3 (Zeit) when fewer columns are present.
    """
    # Collect all day-token match positions.
    tokens = list(_DAY_TOKEN.finditer(block_text))
    if not tokens:
        return []

    lines: list[dict[str, Any]] = []
    line_no = 0

    for i, tok in enumerate(tokens):
        day = int(tok.group(1))
        weekday = tok.group(2).capitalize()

        # Slice the cell: from end of this day-token to start of next (or block end).
        cell_start = tok.end()
        cell_end = tokens[i + 1].start() if i + 1 < len(tokens) else len(block_text)
        cell = block_text[cell_start:cell_end].strip()

        # Skip absence / weekend / empty cells.
        # - Empty cell (nothing between two day tokens)
        # - Cell starting with dashes: pure "---" absence AND weekly-summary blocks
        #   that appear inline after the last Sa/So token in Format B.
        # - Cell starting with "A?" alone (absence-only marker)
        if not cell:
            continue
        stripped_cell = cell.strip()
        # Cells starting with one or more dashes signal absence or a KW-summary block.
        if re.match(r"^[-—]+", stripped_cell):
            continue
        # Pure "A?" or similar non-time absence codes
        if re.match(r"^[A-Z]\?\s*$", stripped_cell):
            continue

        valid_times = _extract_valid_times(cell)
        if not valid_times:
            # No usable time data (weekly summaries, KW lines, etc.)
            continue

        # Column mapping: 0=Anmeldung, 1=Abmeldung, 2=Pause, 3=Zeit, 4=Soll, 5=Ist
        kommt = valid_times[0] if len(valid_times) >= 1 else None
        geht = valid_times[1] if len(valid_times) >= 2 else None
        pause = valid_times[2] if len(valid_times) >= 3 else None
        # Use Ist (index 5) as the net worked hours; fall back to Zeit (index 3).
        if len(valid_times) >= 6:
            ist = valid_times[5]
        elif len(valid_times) >= 4:
            ist = valid_times[3]
        else:
            ist = None

        line_no += 1
        entry: dict[str, Any] = {
            "line_no": line_no,
            "extraction_source": "tisoware_ocr",
            "confidence": "0.75",
            "raw_text": f"{day:02d}.{weekday} {cell}"[:300],
            "datum_tag": day,
            "wochentag": weekday,
        }
        if kommt:
            entry["kommt_zeit"] = kommt
        if geht:
            entry["geht_zeit"] = geht
        if pause:
            entry["abzug_pause"] = pause
        if ist:
            entry["stunden_arbeitszeit"] = ist

        lines.append(entry)

    return lines


# expose internal helper for testing / smoke scripts
extract_day_lines = _extract_day_lines


# ---------------------------------------------------------------------------
# Summary extraction
# ---------------------------------------------------------------------------


def _extract_totals(block_text: str) -> TisowaareTotals:
    brutto = _BRUTTOSOLLZEIT.search(block_text)
    ist = _ISTZEIT.search(block_text)
    saldo = _SALDO.search(block_text)
    return TisowaareTotals(
        bruttosollzeit=brutto.group(1) if brutto else None,
        istzeit=ist.group(1) if ist else None,
        saldo=saldo.group(1) if saldo else None,
    )


# ---------------------------------------------------------------------------
# Segmentation
# ---------------------------------------------------------------------------


def _segment_employees(text: str) -> dict[str, str]:
    """Split text into per-Personalnr blocks (merged across pages).

    Uses ``finditer`` without ``^`` so it works on both multi-line (Format A)
    and single-line (Format B) text.  Consecutive blocks with the same
    Personalnr (e.g. page 1 + page 2 of the same employee) are merged.
    """
    anchors = list(_PERSONALNR_RE.finditer(text))
    if not anchors:
        return {}

    blocks: dict[str, str] = {}
    for idx, m in enumerate(anchors):
        personalnr = _normalize_personalnr(m.group(2))
        start = m.start()
        end = anchors[idx + 1].start() if idx + 1 < len(anchors) else len(text)
        chunk = text[start:end]
        if personalnr in blocks:
            blocks[personalnr] += "\n" + chunk
        else:
            blocks[personalnr] = chunk

    return blocks


# ---------------------------------------------------------------------------
# Per-block extraction
# ---------------------------------------------------------------------------


def _extract_employee(personalnr: str, block_text: str) -> TisowarzEmployee | None:
    """Extract one employee from their merged block text."""
    m = _PERSONALNR_RE.search(block_text)
    if not m:
        return None

    surname = m.group(1).strip()
    month_label = m.group(3).strip()
    year_label = m.group(4).strip()
    period_label = f"{month_label} {year_label}"
    period_month = _month_number(month_label)
    try:
        period_year = int(year_label)
    except ValueError:
        period_year = None

    # Firstname: first uppercase token before "Kostenstelle" (may be glued, no space).
    km = _KOSTENSTELLE_RE.search(block_text[m.start():])
    firstname = km.group(1).strip() if km else ""
    kostenstelle_raw = km.group(2).strip() if km else None
    # kostenstelle_raw may be followed by "Personengrp." in text-layer — already stopped.
    kostenstelle = kostenstelle_raw or None

    worker_name = f"{surname} {firstname}".strip()

    lines = _extract_day_lines(block_text)
    totals = _extract_totals(block_text)

    return TisowarzEmployee(
        personalnr=personalnr,
        surname=surname,
        firstname=firstname,
        worker_name=worker_name,
        period_month=period_month,
        period_year=period_year,
        period_label=period_label,
        kostenstelle=kostenstelle,
        lines=lines,
        totals=totals,
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def extract_tisoware(text: str) -> list[TisowarzEmployee]:
    """Parse the full text of a Tisoware PDF and return per-employee records.

    Returns an empty list when no Personalnr anchors are found (not a
    Tisoware document, or OCR/text quality too low).

    Supports both Format A (scanned, multi-line) and Format B (text-layer,
    single-line) transparently.
    """
    blocks = _segment_employees(text)
    employees: list[TisowarzEmployee] = []
    for personalnr, block_text in blocks.items():
        emp = _extract_employee(personalnr, block_text)
        if emp is not None:
            employees.append(emp)
    return employees


__all__ = [
    "TisowaareTotals",
    "TisowarzEmployee",
    "extract_tisoware",
    "extract_day_lines",
]
