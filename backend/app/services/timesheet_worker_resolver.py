"""Document-driven subcontractor (worker) resolution for timesheets.

Resolves worker names extracted *from the timesheet document* against the
``contractors`` master table. This is intentionally independent of the mail
sender/recipient prematch: on a timesheet the sender (e.g. the agency) is not
the worker whose hours are billed. Isolated from invoice identity logic.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.contractor import Contractor

_STOP_TOKENS = {"gmbh", "kg", "ohg", "ug", "co", "und", "and", "der", "die", "das"}


@dataclass(slots=True)
class WorkerCandidate:
    contractor_id: str
    label: str
    score: float


@dataclass(slots=True)
class WorkerMatch:
    query_name: str
    contractor_id: Optional[str] = None
    contractor_label: Optional[str] = None
    confidence: float = 0.0
    needs_review: bool = True
    reason: str = "no_match"
    candidates: list[WorkerCandidate] = field(default_factory=list)


def _ascii_fold(value: str) -> str:
    s = unicodedata.normalize("NFKD", value or "")
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def _name_tokens(value: str | None) -> frozenset[str]:
    raw = _ascii_fold(str(value or "")).lower()
    raw = raw.replace(",", " ")
    parts = re.split(r"[^a-z0-9]+", raw)
    return frozenset(p for p in parts if len(p) >= 2 and p not in _STOP_TOKENS)


def _contractor_tokens(c: Contractor) -> frozenset[str]:
    return _name_tokens(f"{c.contractor_name or ''} {c.contractor_first_name or ''}")


def _contractor_label(c: Contractor) -> str:
    first = (c.contractor_first_name or "").strip()
    name = (c.contractor_name or "").strip()
    return f"{name}, {first}".strip(", ") if first else name


def _load_contractors(db: Session) -> list[Contractor]:
    return list(
        db.execute(
            select(Contractor).where(
                Contractor.deleted_at.is_(None),
                Contractor.contractor_active.is_(True),
            )
        ).scalars().all()
    )


def resolve_worker(
    db: Session,
    name: str,
    *,
    contractors: Optional[list[Contractor]] = None,
) -> WorkerMatch:
    query_tokens = _name_tokens(name)
    match = WorkerMatch(query_name=str(name or "").strip())
    if not query_tokens:
        match.reason = "empty_name"
        return match

    rows = contractors if contractors is not None else _load_contractors(db)
    scored: list[tuple[float, Contractor]] = []
    for c in rows:
        ct = _contractor_tokens(c)
        if not ct:
            continue
        overlap = query_tokens & ct
        if not overlap:
            continue
        if query_tokens == ct:
            score = 1.0
        elif query_tokens <= ct or ct <= query_tokens:
            score = 0.85
        elif len(overlap) >= 2:
            score = 0.7
        else:
            # single shared token (e.g. only a surname) -> ambiguous
            score = 0.4
        scored.append((score, c))

    if not scored:
        match.reason = "no_contractor_match"
        return match

    scored.sort(key=lambda x: x[0], reverse=True)
    match.candidates = [
        WorkerCandidate(contractor_id=str(c.id), label=_contractor_label(c), score=round(s, 2))
        for s, c in scored[:5]
    ]

    best_score, best = scored[0]
    tie = sum(1 for s, _ in scored if abs(s - best_score) < 1e-6)
    match.contractor_id = str(best.id)
    match.contractor_label = _contractor_label(best)
    match.confidence = round(best_score, 2)

    if best_score >= 0.85 and tie == 1:
        match.needs_review = False
        match.reason = "confident_match"
    elif tie > 1:
        match.needs_review = True
        match.reason = "ambiguous_multiple_candidates"
    else:
        match.needs_review = True
        match.reason = "low_confidence"
    return match


def resolve_workers(db: Session, names: list[str]) -> list[WorkerMatch]:
    contractors = _load_contractors(db)
    seen: set[str] = set()
    out: list[WorkerMatch] = []
    for name in names:
        key = str(name or "").strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(resolve_worker(db, name, contractors=contractors))
    return out


__all__ = ["WorkerCandidate", "WorkerMatch", "resolve_worker", "resolve_workers"]
