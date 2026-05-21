"""Global OCR text cache (content_hash keyed)."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_ocr_cache import DocumentOcrCache


def get_ocr_cache(db: Session, *, content_hash: str) -> DocumentOcrCache | None:
    key = str(content_hash or "").strip()
    if not key:
        return None
    return db.execute(
        select(DocumentOcrCache).where(DocumentOcrCache.content_hash == key).limit(1)
    ).scalar_one_or_none()


def upsert_ocr_cache(
    db: Session,
    *,
    content_hash: str,
    text_original: str | None,
    text_german: str | None,
    source: str | None,
    flags: list[str] | None = None,
    file_name: str | None = None,
    mime_type: str | None = None,
) -> DocumentOcrCache:
    key = str(content_hash or "").strip()
    if not key:
        raise ValueError("content_hash_required")
    row = get_ocr_cache(db, content_hash=key)
    if row is None:
        row = DocumentOcrCache(content_hash=key)
        db.add(row)
    row.text_original = (text_original or "")[:20000] or None
    row.text_german = (text_german or "")[:20000] or None
    row.extraction_source = source
    row.vision_flags = {"flags": list(flags or [])}
    row.file_name = file_name
    row.mime_type = mime_type
    db.flush()
    return row
