"""Contractor contact API schemas."""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ContractorContactBase(BaseModel):
    contractor_id: UUID
    first_name: str | None = Field(default=None, max_length=255)
    last_name: str = Field(max_length=255)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    position: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=10000)
    active: bool = True


class ContractorContactCreate(ContractorContactBase):
    pass


class ContractorContactUpdate(BaseModel):
    contractor_id: UUID | None = None
    first_name: str | None = Field(default=None, max_length=255)
    last_name: str | None = Field(default=None, max_length=255)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    position: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=10000)
    active: bool | None = None


class ContractorContactRead(ContractorContactBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    created_at: datetime
    updated_at: datetime
