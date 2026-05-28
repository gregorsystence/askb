"""Mandant and mandant-contact API schemas."""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class MandantBase(BaseModel):
    company_name: str = Field(min_length=1, max_length=255)
    street: str | None = Field(default=None, max_length=4000)
    house_number: str | None = Field(default=None, max_length=32)
    postal_code: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, max_length=128)
    country: str = Field(default="Deutschland", max_length=128)
    status: str = Field(default="active", max_length=32)
    notes: str | None = Field(default=None, max_length=20000)
    email_domain: str | None = Field(default=None, max_length=255)
    owner_first_name: str | None = Field(default=None, max_length=255)
    owner_last_name: str | None = Field(default=None, max_length=255)


class MandantCreate(MandantBase):
    pass


class MandantUpdate(BaseModel):
    company_name: str | None = Field(default=None, min_length=1, max_length=255)
    street: str | None = Field(default=None, max_length=4000)
    house_number: str | None = Field(default=None, max_length=32)
    postal_code: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, max_length=128)
    country: str | None = Field(default=None, max_length=128)
    status: str | None = Field(default=None, max_length=32)
    notes: str | None = Field(default=None, max_length=20000)
    email_domain: str | None = Field(default=None, max_length=255)
    owner_first_name: str | None = Field(default=None, max_length=255)
    owner_last_name: str | None = Field(default=None, max_length=255)


class MandantRead(MandantBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_name_normalized: str
    created_at: datetime
    updated_at: datetime


class MandantContactBase(BaseModel):
    mandant_id: UUID
    first_name: str | None = Field(default=None, max_length=255)
    last_name: str = Field(min_length=1, max_length=255)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    mobile_phone: str | None = Field(default=None, max_length=64)
    email_aliases: list[str] | None = Field(default=None)
    position: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=10000)
    active: bool = True


class MandantContactCreate(MandantContactBase):
    pass


class MandantContactUpdate(BaseModel):
    mandant_id: UUID | None = None
    first_name: str | None = Field(default=None, max_length=255)
    last_name: str | None = Field(default=None, min_length=1, max_length=255)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    mobile_phone: str | None = Field(default=None, max_length=64)
    email_aliases: list[str] | None = Field(default=None)
    position: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=10000)
    active: bool | None = None


class MandantContactRead(MandantContactBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    created_at: datetime
    updated_at: datetime


class MandantBankBase(BaseModel):
    mandant_id: UUID
    bankname: str = Field(min_length=1, max_length=255)
    blz: str | None = Field(default=None, max_length=32)
    iban: str | None = Field(default=None, max_length=64)
    kontonummer: str | None = Field(default=None, max_length=64)
    adresse: str | None = Field(default=None, max_length=10000)
    bank_aktiv: bool = True


class MandantBankCreate(MandantBankBase):
    pass


class MandantBankUpdate(BaseModel):
    mandant_id: UUID | None = None
    bankname: str | None = Field(default=None, min_length=1, max_length=255)
    blz: str | None = Field(default=None, max_length=32)
    iban: str | None = Field(default=None, max_length=64)
    kontonummer: str | None = Field(default=None, max_length=64)
    adresse: str | None = Field(default=None, max_length=10000)
    bank_aktiv: bool | None = None


class MandantBankRead(MandantBankBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    mandant_firma: str | None = None
    created_at: datetime
    updated_at: datetime

