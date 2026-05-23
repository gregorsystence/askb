"""Load doc-type classification buzzwords from document_value_buzzwords."""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_value_buzzword import DocumentValueBuzzword
from app.services.doc_type_registry import normalize_doc_type_code

_FIELD_KEY_PREFIX = "doc_type_"


def _code_from_field_key(field_key: str) -> str:
    key = str(field_key or "").strip().lower()
    if not key.startswith(_FIELD_KEY_PREFIX):
        return ""
    return normalize_doc_type_code(key[len(_FIELD_KEY_PREFIX) :])


@lru_cache(maxsize=1)
def _compiled_patterns(rows: tuple[tuple[str, str, str, int, bool], ...]) -> list[tuple[str, re.Pattern[str], int]]:
    compiled: list[tuple[str, re.Pattern[str], int]] = []
    for field_key, pattern, _locale, priority, is_regex in rows:
        code = _code_from_field_key(field_key)
        if not code:
            continue
        try:
            if is_regex:
                compiled.append((code, re.compile(pattern, re.IGNORECASE), priority))
            else:
                compiled.append((code, re.compile(re.escape(pattern), re.IGNORECASE), priority))
        except re.error:
            continue
    compiled.sort(key=lambda item: item[2], reverse=True)
    return compiled


def load_doc_type_buzzword_rows(db: Session) -> tuple[tuple[str, str, str, int, bool], ...]:
    rows = db.execute(
        select(
            DocumentValueBuzzword.field_key,
            DocumentValueBuzzword.pattern,
            DocumentValueBuzzword.locale,
            DocumentValueBuzzword.priority,
            DocumentValueBuzzword.is_regex,
        )
        .where(
            DocumentValueBuzzword.deleted_at.is_(None),
            DocumentValueBuzzword.is_active.is_(True),
            DocumentValueBuzzword.field_key.like(f"{_FIELD_KEY_PREFIX}%"),
        )
        .order_by(DocumentValueBuzzword.priority.desc())
    ).all()
    return tuple(
        (str(field_key), str(pattern), str(locale or ""), int(priority or 100), bool(is_regex))
        for field_key, pattern, locale, priority, is_regex in rows
    )


def build_classification_text_blob(
    *,
    subject: str | None = None,
    body_preview: str | None = None,
    document_text: str | None = None,
    attachment_names: list[str] | None = None,
) -> str:
    """Single searchable blob: mail subject, body, attachment OCR/text, filenames."""
    parts = [
        str(subject or "").strip(),
        str(body_preview or "").strip(),
        str(document_text or "").strip(),
        " ".join(str(name or "").strip() for name in (attachment_names or []) if str(name or "").strip()),
    ]
    return " ".join(part for part in parts if part).strip()[:12000]


def match_doc_type_from_context(
    db: Session | None,
    *,
    subject: str | None = None,
    body_preview: str | None = None,
    document_text: str | None = None,
    attachment_names: list[str] | None = None,
) -> tuple[str | None, list[str], str]:
    blob = build_classification_text_blob(
        subject=subject,
        body_preview=body_preview,
        document_text=document_text,
        attachment_names=attachment_names,
    )
    code, hits = match_doc_type_from_buzzwords(db, blob)
    return code, hits, blob


def match_doc_type_from_buzzwords(db: Session | None, text: str) -> tuple[str | None, list[str]]:
    blob = str(text or "").strip()
    if not blob or db is None:
        return None, []
    rows = load_doc_type_buzzword_rows(db)
    if not rows:
        return None, []
    _compiled_patterns.cache_clear()
    hits: list[tuple[str, str, int]] = []
    for code, pattern, priority in _compiled_patterns(rows):
        match = pattern.search(blob)
        if match:
            hits.append((code, match.group(0), priority))
    if not hits:
        return None, []
    hits.sort(key=lambda item: item[2], reverse=True)
    best_code = hits[0][0]
    matched_terms = [item[1] for item in hits if item[0] == best_code]
    return best_code, matched_terms


def clear_buzzword_cache() -> None:
    _compiled_patterns.cache_clear()


__all__ = [
    "build_classification_text_blob",
    "clear_buzzword_cache",
    "load_doc_type_buzzword_rows",
    "match_doc_type_from_buzzwords",
    "match_doc_type_from_context",
]
