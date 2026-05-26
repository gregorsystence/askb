"""Finanzen Pydantic schemas — Finanzamt (supplier pattern)."""
from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class FinanzamtBase(BaseModel):
    mandant_id: UUID
    name: str | None = Field(default=None, max_length=255)
    company: str | None = Field(default=None, max_length=255)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    mobile_phone: str | None = Field(default=None, max_length=64)
    fax_number: str | None = Field(default=None, max_length=64)
    street: str | None = Field(default=None, max_length=4000)
    house_number: str | None = Field(default=None, max_length=32)
    postal_code: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, max_length=128)
    country: str | None = Field(default=None, max_length=128)
    file_reference: str | None = Field(default=None, max_length=128)
    tax_id: str | None = Field(default=None, max_length=64)
    status: str = Field(default="active", max_length=32)
    notes: str | None = Field(default=None, max_length=20000)


class FinanzamtCreate(FinanzamtBase):
    pass


class FinanzamtUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    company: str | None = Field(default=None, max_length=255)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    mobile_phone: str | None = Field(default=None, max_length=64)
    fax_number: str | None = Field(default=None, max_length=64)
    street: str | None = Field(default=None, max_length=4000)
    house_number: str | None = Field(default=None, max_length=32)
    postal_code: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, max_length=128)
    country: str | None = Field(default=None, max_length=128)
    file_reference: str | None = Field(default=None, max_length=128)
    tax_id: str | None = Field(default=None, max_length=64)
    status: str | None = Field(default=None, max_length=32)
    notes: str | None = Field(default=None, max_length=20000)


class FinanzamtRead(FinanzamtBase):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name_normalized: str
    created_at: datetime
    updated_at: datetime


class FinanzamtContactBase(BaseModel):
    finanzamt_id: UUID
    first_name: str | None = Field(default=None, max_length=255)
    last_name: str | None = Field(default=None, max_length=255)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    position: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=10000)
    active: bool = True


class FinanzamtContactCreate(FinanzamtContactBase):
    pass


class FinanzamtContactUpdate(BaseModel):
    finanzamt_id: UUID | None = None
    first_name: str | None = Field(default=None, max_length=255)
    last_name: str | None = Field(default=None, max_length=255)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    position: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=10000)
    active: bool | None = None


class FinanzamtContactRead(FinanzamtContactBase):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    created_at: datetime
    updated_at: datetime


class FinanzamtDocumentCreate(BaseModel):
    mandant_id: UUID
    title: str = Field(max_length=512)
    document_date: date | None = None
    doc_type: str | None = Field(default=None, max_length=64)
    storage_path: str | None = Field(default=None, max_length=1024)
    mail_stage_attachment_id: UUID | None = None
    notes: str | None = None


class FinanzamtDocumentRead(FinanzamtDocumentCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    created_at: datetime
    updated_at: datetime


class FinanzamtCaseCreate(BaseModel):
    mandant_id: UUID
    title: str = Field(max_length=512)
    status: str = Field(default="open", max_length=32)
    deadline: date | None = None
    description: str | None = None
    contact_id: UUID | None = None


class FinanzamtCaseUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=512)
    status: str | None = Field(default=None, max_length=32)
    deadline: date | None = None
    description: str | None = None
    contact_id: UUID | None = None


class FinanzamtCaseRead(FinanzamtCaseCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    created_at: datetime
    updated_at: datetime
