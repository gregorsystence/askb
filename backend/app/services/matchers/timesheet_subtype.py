"""DB-driven timesheet subtype detection (isolated, no vendor hardcodes).

Determines the timesheet *format* (``tisoware`` / ``standard_a`` / ``standard_b``)
from deterministic, document-derived markers stored in
``document_value_buzzwords`` (field-key namespace ``timesheet_subtype_*`` and the
shared ``timesheet_exclusion``). This module is consumed only by
``timesheet_bool`` and stays isolated from other doc-type heuristics.

It also flags the invoice-attachment collision ("Anhang zur Rechnung"): a
spreadsheet billing summary that carries hours but belongs to the invoice flow.
Per user contract this is reinforced by mime=xlsx + SentItems folder signals.

The discriminator does NOT change the top-level doc-type code; the caller keeps
``customer_timesheet`` / ``subcontractor_timesheet`` and carries the subtype as
metadata.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_value_buzzword import DocumentValueBuzzword

_SUBTYPE_PREFIX = "timesheet_subtype_"
_EXCLUSION_KEY = "timesheet_exclusion"

SUBTYPES = ("tisoware", "standard_a", "standard_b", "kinetics")

# Confidence floors
_HARD_CONFIDENCE = 0.9
_STRUCTURE_ONLY_CONFIDENCE = 0.5


@dataclass(slots=True)
class SubtypeMarker:
    subtype: str
    kind: str  # "hard" | "structure"
    pattern: str
    is_regex: bool
    priority: int


@dataclass(slots=True)
class SubtypeResult:
    subtype: Optional[str] = None
    confidence: float = 0.0
    is_invoice_attachment_collision: bool = False
    collision_reasons: list[str] = field(default_factory=list)
    matched_markers: list[str] = field(default_factory=list)
    scores: dict[str, float] = field(default_factory=dict)
    source: str = "db"


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def _parse_field_key(field_key: str) -> tuple[Optional[str], Optional[str]]:
    """Return (subtype, kind) for a ``timesheet_subtype_<subtype>_<kind>`` key."""
    key = str(field_key or "").strip().lower()
    if not key.startswith(_SUBTYPE_PREFIX):
        return None, None
    rest = key[len(_SUBTYPE_PREFIX):]
    for kind in ("hard", "structure"):
        suffix = f"_{kind}"
        if rest.endswith(suffix):
            subtype = rest[: -len(suffix)]
            if subtype in SUBTYPES:
                return subtype, kind
    return None, None


def load_markers(db: Session) -> tuple[list[SubtypeMarker], list[tuple[str, bool]]]:
    """Load subtype markers and exclusion patterns from the DB."""
    rows = db.execute(
        select(
            DocumentValueBuzzword.field_key,
            DocumentValueBuzzword.pattern,
            DocumentValueBuzzword.priority,
            DocumentValueBuzzword.is_regex,
        ).where(
            DocumentValueBuzzword.deleted_at.is_(None),
            DocumentValueBuzzword.is_active.is_(True),
            DocumentValueBuzzword.field_key.like("timesheet_%"),
        )
    ).all()
    markers: list[SubtypeMarker] = []
    exclusions: list[tuple[str, bool]] = []
    for field_key, pattern, priority, is_regex in rows:
        fk = str(field_key or "")
        if fk == _EXCLUSION_KEY:
            exclusions.append((str(pattern or ""), bool(is_regex)))
            continue
        subtype, kind = _parse_field_key(fk)
        if not subtype or not kind:
            continue
        markers.append(
            SubtypeMarker(
                subtype=subtype,
                kind=kind,
                pattern=str(pattern or ""),
                is_regex=bool(is_regex),
                priority=int(priority or 100),
            )
        )
    return markers, exclusions


@lru_cache(maxsize=256)
def _compile(pattern: str, is_regex: bool) -> Optional[re.Pattern[str]]:
    try:
        if is_regex:
            return re.compile(pattern, re.IGNORECASE)
        return re.compile(re.escape(pattern), re.IGNORECASE)
    except re.error:
        return None


def _matches(pattern: str, is_regex: bool, blob: str) -> bool:
    compiled = _compile(pattern, is_regex)
    if compiled is None:
        return False
    return bool(compiled.search(blob))


def detect_subtype(
    text: str,
    *,
    structure_text: str = "",
    mime_type: Optional[str] = None,
    source_folder: Optional[str] = None,
    db: Optional[Session] = None,
    markers: Optional[list[SubtypeMarker]] = None,
    exclusions: Optional[list[tuple[str, bool]]] = None,
) -> SubtypeResult:
    """Detect timesheet subtype and the invoice-attachment collision.

    ``markers``/``exclusions`` can be supplied directly (DB-empty fallback / tests);
    otherwise they are loaded from ``db``.
    """
    blob = _normalize(f"{text} {structure_text}")
    if markers is None or exclusions is None:
        if db is not None:
            loaded_markers, loaded_exclusions = load_markers(db)
            markers = markers if markers is not None else loaded_markers
            exclusions = exclusions if exclusions is not None else loaded_exclusions
        else:
            markers = markers or []
            exclusions = exclusions or []

    result = SubtypeResult(source="db" if db is not None else "inline")

    # --- collision exclusion (routes to invoice_attachment) ---
    mime = str(mime_type or "").lower()
    folder = str(source_folder or "").lower()
    is_xlsx = "spreadsheet" in mime or mime.endswith("excel") or "xls" in mime
    is_sent = "sent" in folder or "gesendet" in folder
    exclusion_hit = next(
        (pat for pat, is_rx in exclusions if blob and _matches(pat, is_rx, blob)),
        None,
    )
    if exclusion_hit:
        result.is_invoice_attachment_collision = True
        result.collision_reasons.append(f"exclusion_marker:{exclusion_hit}")
    if is_xlsx and is_sent:
        result.is_invoice_attachment_collision = True
        result.collision_reasons.append("xlsx_in_sent_items")

    if not blob:
        return result

    # --- subtype scoring ---
    scores: dict[str, float] = {s: 0.0 for s in SUBTYPES}
    hard_hit: dict[str, bool] = {s: False for s in SUBTYPES}
    matched: list[str] = []
    for m in markers:
        if not _matches(m.pattern, m.is_regex, blob):
            continue
        scores[m.subtype] += float(m.priority)
        matched.append(f"{m.subtype}:{m.kind}:{m.pattern}")
        if m.kind == "hard":
            hard_hit[m.subtype] = True

    result.scores = {s: v for s, v in scores.items() if v > 0}
    result.matched_markers = matched

    # Winner: prefer a subtype with a hard anchor; else the best structure-only score.
    hard_subtypes = [s for s in SUBTYPES if hard_hit[s] and scores[s] > 0]
    if hard_subtypes:
        winner = max(hard_subtypes, key=lambda s: scores[s])
        result.subtype = winner
        result.confidence = max(_HARD_CONFIDENCE, min(1.0, 0.6 + scores[winner] / 1000.0))
        return result

    candidates = [s for s in SUBTYPES if scores[s] > 0]
    if candidates:
        winner = max(candidates, key=lambda s: scores[s])
        result.subtype = winner
        result.confidence = _STRUCTURE_ONLY_CONFIDENCE
    return result


def clear_cache() -> None:
    _compile.cache_clear()


__all__ = [
    "SUBTYPES",
    "SubtypeMarker",
    "SubtypeResult",
    "clear_cache",
    "detect_subtype",
    "load_markers",
]
