"""Pydantic schemas for the document taxonomy API (categories + keywords)."""
from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CategoryNode(BaseModel):
    id: str
    parent_id: str | None = None
    name: str
    slug: str
    level: int
    path: str
    sort_order: int
    is_active: bool
    children: list["CategoryNode"] = Field(default_factory=list)


class CategoryCreate(BaseModel):
    name: str = Field(..., max_length=160)
    parent_id: UUID | None = None
    sort_order: int = 0


class CategoryUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    parent_id: UUID | None = None
    # set true to apply parent_id change (allows moving to root with null)
    move_parent: bool = False
    sort_order: int | None = None
    is_active: bool | None = None


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    parent_id: UUID | None = None
    name: str
    slug: str
    level: int
    path: str
    sort_order: int
    is_active: bool


class KeywordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    slug: str
    usage_count: int
    is_active: bool


class KeywordCreate(BaseModel):
    name: str = Field(..., max_length=160)


CategoryNode.model_rebuild()
