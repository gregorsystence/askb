"""Load contract field buzzwords from document_value_buzzwords."""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_value_buzzword import DocumentValueBuzzword

_DEFAULT_RAHMENVERTRAG_SU = (
    "rahmenvertrag für subunternehmer",
    "rahmenvertrag fur subunternehmer",
    "rahmenvertrag subunternehmer",
    "askb anlagenservice",
    "nachfolgend auftraggeber",
    "nachfolgend auftragnehmer",
    "rahmenvertrag zwischen",
)

_DEFAULT_CONTRACT_UNTIL = (
    "rahmenvertragslaufzeit",
    "laufzeit bis",
    "gültig bis",
    "gueltig bis",
)

_DEFAULT_SIGNATURE_ONLY = (
    "datum",
    "ort",
    "unterschrift",
    "unterzeichnet",
)


def load_literal_buzzwords(db: Session | None, field_key: str, *, fallback: tuple[str, ...] = ()) -> list[str]:
    if db is None:
        return list(fallback)
    rows = db.execute(
        select(DocumentValueBuzzword.pattern).where(
            DocumentValueBuzzword.deleted_at.is_(None),
            DocumentValueBuzzword.is_active.is_(True),
            DocumentValueBuzzword.field_key == field_key,
            DocumentValueBuzzword.is_regex.is_(False),
        ).order_by(DocumentValueBuzzword.priority.desc())
    ).all()
    patterns = [str(row[0]).strip().lower() for row in rows if str(row[0] or "").strip()]
    return patterns or list(fallback)


def load_regex_buzzwords(db: Session | None, field_key: str) -> list[re.Pattern[str]]:
    if db is None:
        return []
    rows = db.execute(
        select(DocumentValueBuzzword.pattern).where(
            DocumentValueBuzzword.deleted_at.is_(None),
            DocumentValueBuzzword.is_active.is_(True),
            DocumentValueBuzzword.field_key == field_key,
            DocumentValueBuzzword.is_regex.is_(True),
        ).order_by(DocumentValueBuzzword.priority.desc())
    ).all()
    compiled: list[re.Pattern[str]] = []
    for row in rows:
        raw = str(row[0] or "").strip()
        if not raw:
            continue
        try:
            compiled.append(re.compile(raw, re.IGNORECASE))
        except re.error:
            continue
    return compiled


def rahmenvertrag_su_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "contract_rahmenvertrag_su", fallback=_DEFAULT_RAHMENVERTRAG_SU)


def contract_until_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "contract_until", fallback=_DEFAULT_CONTRACT_UNTIL)


def signature_only_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "contract_signature_only", fallback=_DEFAULT_SIGNATURE_ONLY)


__all__ = [
    "contract_until_markers",
    "load_literal_buzzwords",
    "load_regex_buzzwords",
    "rahmenvertrag_su_markers",
    "signature_only_markers",
]
