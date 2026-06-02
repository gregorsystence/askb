"""Standalone, importable document taxonomy service.

This module is the single integration point for the document category tree and
the keyword vocabulary. It is intentionally decoupled from any concrete document
table: other doc-type flows integrate purely by importing the helpers here
(``set_document_category`` / ``set_document_keywords`` / ``read_taxonomy``) plus
a ``category_id`` column and a ``keywords`` array column on their own row.

Categories use an adjacency list (``parent_id``) with cached ``level`` and a
materialized slug ``path`` for breadcrumb and subtree queries. Keywords are a
flat vocabulary (WordPress-tag style); documents store keyword slugs in an
array column.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.document_category import DocumentCategory
from app.models.document_keyword import DocumentKeyword

MAX_CATEGORY_DEPTH = 3


# --- slug helpers ---------------------------------------------------------


def slugify(value: str) -> str:
    """Return a lowercase ascii slug (umlauts transliterated)."""
    text = str(value or "").strip().lower()
    replacements = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text or "kategorie"


def normalize_keyword(value: str) -> str:
    return slugify(value)


# --- category tree --------------------------------------------------------


def _serialize_category(row: DocumentCategory) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "parent_id": str(row.parent_id) if row.parent_id else None,
        "name": row.name,
        "slug": row.slug,
        "level": int(row.level),
        "path": row.path,
        "sort_order": int(row.sort_order),
        "is_active": bool(row.is_active),
    }


def list_categories(db: Session, *, include_inactive: bool = False) -> list[DocumentCategory]:
    stmt = select(DocumentCategory).where(DocumentCategory.deleted_at.is_(None))
    if not include_inactive:
        stmt = stmt.where(DocumentCategory.is_active.is_(True))
    stmt = stmt.order_by(DocumentCategory.level, DocumentCategory.sort_order, DocumentCategory.name)
    return list(db.execute(stmt).scalars().all())


def build_category_tree(db: Session, *, include_inactive: bool = False) -> list[dict[str, Any]]:
    """Return the category forest as nested dicts (roots with ``children``)."""
    rows = list_categories(db, include_inactive=include_inactive)
    nodes: dict[str, dict[str, Any]] = {}
    for row in rows:
        node = _serialize_category(row)
        node["children"] = []
        nodes[node["id"]] = node
    roots: list[dict[str, Any]] = []
    for node in nodes.values():
        parent_id = node["parent_id"]
        if parent_id and parent_id in nodes:
            nodes[parent_id]["children"].append(node)
        else:
            roots.append(node)
    return roots


def get_category(db: Session, category_id: UUID) -> DocumentCategory | None:
    row = db.get(DocumentCategory, category_id)
    if row is None or row.deleted_at is not None:
        return None
    return row


def _compute_level_and_path(db: Session, parent: DocumentCategory | None, slug: str) -> tuple[int, str]:
    if parent is None:
        return 1, slug
    return int(parent.level) + 1, f"{parent.path}/{slug}" if parent.path else slug


def _unique_slug(db: Session, parent_id: UUID | None, base_slug: str, *, exclude_id: UUID | None = None) -> str:
    slug = base_slug
    suffix = 2
    while True:
        stmt = select(DocumentCategory.id).where(
            DocumentCategory.deleted_at.is_(None),
            DocumentCategory.slug == slug,
        )
        if parent_id is None:
            stmt = stmt.where(DocumentCategory.parent_id.is_(None))
        else:
            stmt = stmt.where(DocumentCategory.parent_id == parent_id)
        if exclude_id is not None:
            stmt = stmt.where(DocumentCategory.id != exclude_id)
        if db.execute(stmt).first() is None:
            return slug
        slug = f"{base_slug}-{suffix}"
        suffix += 1


def create_category(
    db: Session,
    *,
    name: str,
    parent_id: UUID | None = None,
    sort_order: int = 0,
) -> DocumentCategory:
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("category_name_required")
    parent: DocumentCategory | None = None
    if parent_id is not None:
        parent = get_category(db, parent_id)
        if parent is None:
            raise ValueError("parent_not_found")
        if int(parent.level) >= MAX_CATEGORY_DEPTH:
            raise ValueError(f"max_depth_exceeded:{MAX_CATEGORY_DEPTH}")
    base_slug = slugify(clean_name)
    slug = _unique_slug(db, parent_id, base_slug)
    level, path = _compute_level_and_path(db, parent, slug)
    row = DocumentCategory(
        parent_id=parent_id,
        name=clean_name,
        slug=slug,
        level=level,
        path=path,
        sort_order=sort_order,
        is_active=True,
    )
    db.add(row)
    db.flush()
    return row


def _refresh_subtree_paths(db: Session, parent: DocumentCategory) -> None:
    """Recompute level/path for all descendants of ``parent`` after a move/rename."""
    children = db.execute(
        select(DocumentCategory).where(
            DocumentCategory.deleted_at.is_(None),
            DocumentCategory.parent_id == parent.id,
        )
    ).scalars().all()
    for child in children:
        child.level = int(parent.level) + 1
        child.path = f"{parent.path}/{child.slug}" if parent.path else child.slug
        _refresh_subtree_paths(db, child)


def update_category(
    db: Session,
    category_id: UUID,
    *,
    name: str | None = None,
    parent_id: UUID | None = None,
    parent_id_set: bool = False,
    sort_order: int | None = None,
    is_active: bool | None = None,
) -> DocumentCategory:
    row = get_category(db, category_id)
    if row is None:
        raise ValueError("category_not_found")

    if parent_id_set:
        if parent_id == row.id:
            raise ValueError("category_parent_self")
        new_parent: DocumentCategory | None = None
        if parent_id is not None:
            new_parent = get_category(db, parent_id)
            if new_parent is None:
                raise ValueError("parent_not_found")
            # prevent moving under own descendant
            if row.path and (new_parent.path == row.path or new_parent.path.startswith(f"{row.path}/")):
                raise ValueError("category_parent_descendant")
            if int(new_parent.level) >= MAX_CATEGORY_DEPTH:
                raise ValueError(f"max_depth_exceeded:{MAX_CATEGORY_DEPTH}")
        row.parent_id = parent_id
        new_slug = _unique_slug(db, parent_id, row.slug, exclude_id=row.id)
        row.slug = new_slug
        row.level, row.path = _compute_level_and_path(db, new_parent, row.slug)

    if name is not None:
        clean_name = str(name).strip()
        if not clean_name:
            raise ValueError("category_name_required")
        row.name = clean_name
        base_slug = slugify(clean_name)
        row.slug = _unique_slug(db, row.parent_id, base_slug, exclude_id=row.id)
        parent = get_category(db, row.parent_id) if row.parent_id else None
        row.level, row.path = _compute_level_and_path(db, parent, row.slug)

    if sort_order is not None:
        row.sort_order = int(sort_order)
    if is_active is not None:
        row.is_active = bool(is_active)

    db.flush()
    _refresh_subtree_paths(db, row)
    db.flush()
    return row


def delete_category(db: Session, category_id: UUID) -> None:
    """Soft-delete a category. Only allowed when it has no active children."""
    row = get_category(db, category_id)
    if row is None:
        raise ValueError("category_not_found")
    child = db.execute(
        select(DocumentCategory.id).where(
            DocumentCategory.deleted_at.is_(None),
            DocumentCategory.parent_id == row.id,
        ).limit(1)
    ).first()
    if child is not None:
        raise ValueError("category_has_children")
    row.deleted_at = datetime.now(UTC)
    db.flush()


# --- keyword vocabulary ---------------------------------------------------


def suggest_keywords(db: Session, prefix: str | None = None, *, limit: int = 20) -> list[DocumentKeyword]:
    stmt = select(DocumentKeyword).where(
        DocumentKeyword.deleted_at.is_(None),
        DocumentKeyword.is_active.is_(True),
    )
    p = str(prefix or "").strip().lower()
    if p:
        like = f"%{p}%"
        stmt = stmt.where(func.lower(DocumentKeyword.name).like(like) | DocumentKeyword.slug.like(like))
    stmt = stmt.order_by(DocumentKeyword.usage_count.desc(), DocumentKeyword.name).limit(limit)
    return list(db.execute(stmt).scalars().all())


def upsert_keyword(db: Session, name: str) -> DocumentKeyword | None:
    clean = str(name or "").strip()
    if not clean:
        return None
    slug = normalize_keyword(clean)
    if not slug:
        return None
    row = db.execute(
        select(DocumentKeyword).where(DocumentKeyword.slug == slug)
    ).scalar_one_or_none()
    if row is None:
        row = DocumentKeyword(name=clean, slug=slug, usage_count=0, is_active=True)
        db.add(row)
        db.flush()
    elif row.deleted_at is not None:
        row.deleted_at = None
        row.is_active = True
    return row


def upsert_keywords(db: Session, names: list[str]) -> list[str]:
    """Upsert keyword vocabulary entries and return the list of unique slugs."""
    slugs: list[str] = []
    for name in names or []:
        row = upsert_keyword(db, name)
        if row is not None and row.slug not in slugs:
            slugs.append(row.slug)
    return slugs


# --- document helpers (reusable across doc-type rows) ---------------------


def set_document_category(db: Session, row: Any, category_id: UUID | str | None) -> None:
    """Assign a category to any document row exposing a ``category_id`` column."""
    if not hasattr(row, "category_id"):
        raise AttributeError("document_row_missing_category_id")
    if category_id in (None, ""):
        row.category_id = None
        return
    cid = category_id if isinstance(category_id, UUID) else UUID(str(category_id))
    if get_category(db, cid) is None:
        raise ValueError("category_not_found")
    row.category_id = cid


def set_document_keywords(db: Session, row: Any, names: list[str] | None) -> list[str]:
    """Set keyword slugs on a document row exposing a ``keywords`` column.

    Upserts the vocabulary, increments usage counts for newly added keywords,
    and writes the slug array onto the row. Returns the stored slugs.
    """
    if not hasattr(row, "keywords"):
        raise AttributeError("document_row_missing_keywords")
    previous = set(row.keywords or [])
    slugs = upsert_keywords(db, names or [])
    added = [s for s in slugs if s not in previous]
    if added:
        db.execute(
            DocumentKeyword.__table__.update()
            .where(DocumentKeyword.slug.in_(added))
            .values(usage_count=DocumentKeyword.usage_count + 1)
        )
    row.keywords = slugs
    return slugs


def read_taxonomy(db: Session, row: Any) -> dict[str, Any]:
    """Return a display-ready taxonomy snapshot for a document row."""
    out: dict[str, Any] = {"category": None, "keywords": list(getattr(row, "keywords", None) or [])}
    cid = getattr(row, "category_id", None)
    if cid:
        cat = get_category(db, cid if isinstance(cid, UUID) else UUID(str(cid)))
        if cat is not None:
            out["category"] = _serialize_category(cat)
    return out
