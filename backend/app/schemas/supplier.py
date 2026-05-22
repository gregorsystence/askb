"""Supplier API schemas."""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class SupplierBase(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    company: str | None = Field(default=None, max_length=255)
    first_name: str | None = Field(default=None, max_length=255)
    category: str | None = Field(default=None, max_length=128)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    mobile_phone: str | None = Field(default=None, max_length=64)
    fax_number: str | None = Field(default=None, max_length=64)
    street: str | None = Field(default=None, max_length=4000)
    house_number: str | None = Field(default=None, max_length=32)
    postal_code: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, max_length=128)
    country: str | None = Field(default=None, max_length=128)
    tax_id: str | None = Field(default=None, max_length=64)
    kundennummer: str | None = Field(default=None, max_length=64)
    status: str = Field(default="active", max_length=32)
    notes: str | None = Field(default=None, max_length=20000)
    email_domain: str | None = Field(default=None, max_length=255)


class SupplierCreate(SupplierBase):
    pass


class SupplierUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    company: str | None = Field(default=None, max_length=255)
    first_name: str | None = Field(default=None, max_length=255)
    category: str | None = Field(default=None, max_length=128)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    mobile_phone: str | None = Field(default=None, max_length=64)
    fax_number: str | None = Field(default=None, max_length=64)
    street: str | None = Field(default=None, max_length=4000)
    house_number: str | None = Field(default=None, max_length=32)
    postal_code: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, max_length=128)
    country: str | None = Field(default=None, max_length=128)
    tax_id: str | None = Field(default=None, max_length=64)
    kundennummer: str | None = Field(default=None, max_length=64)
    status: str | None = Field(default=None, max_length=32)
    notes: str | None = Field(default=None, max_length=20000)
    email_domain: str | None = Field(default=None, max_length=255)


class SupplierRead(SupplierBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name_normalized: str
    created_at: datetime
    updated_at: datetime


class SupplierContactBase(BaseModel):
    supplier_id: UUID
    first_name: str | None = Field(default=None, max_length=255)
    last_name: str | None = Field(default=None, max_length=255)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    position: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=10000)
    active: bool = True


class SupplierContactCreate(SupplierContactBase):
    pass


class SupplierContactUpdate(BaseModel):
    supplier_id: UUID | None = None
    first_name: str | None = Field(default=None, max_length=255)
    last_name: str | None = Field(default=None, max_length=255)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    position: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=10000)
    active: bool | None = None


class SupplierContactRead(SupplierContactBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    created_at: datetime
    updated_at: datetime
