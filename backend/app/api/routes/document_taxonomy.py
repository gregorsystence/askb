"""Document taxonomy API: hierarchical categories + flat keyword vocabulary.

Standalone endpoints used for classification, search and display. They never
touch document tables — only the decoupled ``documents_categories`` /
``documents_keywords`` vocabularies.
"""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.user import User
from app.schemas.document_taxonomy import (
    CategoryCreate,
    CategoryNode,
    CategoryRead,
    CategoryUpdate,
    KeywordCreate,
    KeywordRead,
)
from app.services import document_taxonomy as taxonomy

router = APIRouter(prefix="/document-taxonomy", tags=["document-taxonomy"])


# --- categories -----------------------------------------------------------


@router.get("/categories", response_model=list[CategoryNode], summary="Category tree")
def get_category_tree(
    include_inactive: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[CategoryNode]:
    tree = taxonomy.build_category_tree(db, include_inactive=include_inactive)
    return [CategoryNode.model_validate(node) for node in tree]


@router.post("/categories", response_model=CategoryRead, status_code=201, summary="Create category")
def create_category(
    payload: CategoryCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> CategoryRead:
    try:
        row = taxonomy.create_category(
            db,
            name=payload.name,
            parent_id=payload.parent_id,
            sort_order=payload.sort_order,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    db.refresh(row)
    return CategoryRead.model_validate(row)


@router.patch("/categories/{category_id}", response_model=CategoryRead, summary="Update / move category")
def update_category(
    category_id: UUID,
    payload: CategoryUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> CategoryRead:
    try:
        row = taxonomy.update_category(
            db,
            category_id,
            name=payload.name,
            parent_id=payload.parent_id,
            parent_id_set=payload.move_parent,
            sort_order=payload.sort_order,
            is_active=payload.is_active,
        )
    except ValueError as exc:
        detail = str(exc)
        code = 404 if detail == "category_not_found" else 400
        raise HTTPException(status_code=code, detail=detail) from exc
    db.commit()
    db.refresh(row)
    return CategoryRead.model_validate(row)


@router.delete("/categories/{category_id}", status_code=204, summary="Soft-delete empty category")
def delete_category(
    category_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> None:
    try:
        taxonomy.delete_category(db, category_id)
    except ValueError as exc:
        detail = str(exc)
        code = 404 if detail == "category_not_found" else 409
        raise HTTPException(status_code=code, detail=detail) from exc
    db.commit()


# --- keywords -------------------------------------------------------------


@router.get("/keywords", response_model=list[KeywordRead], summary="Keyword autocomplete")
def list_keywords(
    q: str | None = None,
    limit: int = 20,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[KeywordRead]:
    rows = taxonomy.suggest_keywords(db, q, limit=max(1, min(limit, 100)))
    return [KeywordRead.model_validate(r) for r in rows]


@router.post("/keywords", response_model=KeywordRead, status_code=201, summary="Create keyword")
def create_keyword(
    payload: KeywordCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> KeywordRead:
    row = taxonomy.upsert_keyword(db, payload.name)
    if row is None:
        raise HTTPException(status_code=400, detail="keyword_invalid")
    db.commit()
    db.refresh(row)
    return KeywordRead.model_validate(row)
