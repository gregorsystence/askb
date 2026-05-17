"""Supplier API schemas."""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class SupplierBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    category: str | None = Field(default=None, max_length=128)
    email: str | None = Field(default=None, max_length=255)
    status: str = Field(default="active", max_length=32)
    notes: str | None = Field(default=None, max_length=20000)


class SupplierCreate(SupplierBase):
    pass


class SupplierUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    category: str | None = Field(default=None, max_length=128)
    email: str | None = Field(default=None, max_length=255)
    status: str | None = Field(default=None, max_length=32)
    notes: str | None = Field(default=None, max_length=20000)


class SupplierRead(SupplierBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name_normalized: str
    created_at: datetime
    updated_at: datetime
