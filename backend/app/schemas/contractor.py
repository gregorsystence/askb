"""Contractor API schemas."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ContractorAddressPatch(BaseModel):
    street: str | None = Field(default=None, max_length=4000)
    house_number: str | None = Field(default=None, max_length=32)
    postal_code: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, max_length=128)
    country: str | None = Field(default=None, max_length=128)


class ContractorDerivedApplyRequest(BaseModel):
    address: ContractorAddressPatch | None = None
    phone: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=255)
    tax_id_pl_nip: str | None = Field(default=None, max_length=32)
    overwrite: bool = False


class ContractorListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    contractor_name: str
    contractor_first_name: str | None = None
    contractor_company: str | None = None
    contractor_phone: str | None = None
    contractor_email: str | None = None
    contractor_email_alt_1: str | None = None
    contractor_email_alt_2: str | None = None
    contractor_sstart: date | None = None
    contractor_contract_nr_germany: str | None = None
    contractor_contract_nr_poland: str | None = None
    contractor_street: str | None = None
    contractor_house_number: str | None = None
    contractor_postal_code: str | None = None
    contractor_city: str | None = None
    contractor_country: str | None = None
    contractor_tax_id_pl_nip: str | None = None
    contractor_photo_path: str | None = None
    contractor_active: bool
    created_at: datetime
    updated_at: datetime


class ContractorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    contractor_name: str
    contractor_first_name: str | None = None
    contractor_name_normalized: str
    contractor_email: str | None = None
    contractor_phone: str | None = None
    contractor_street: str | None = None
    contractor_house_number: str | None = None
    contractor_postal_code: str | None = None
    contractor_city: str | None = None
    contractor_country: str | None = None
    contractor_area: str | None = None
    contractor_active: bool
    contractor_notes: str | None = None
    contractor_default_hourly_rate: Decimal | None = None
    contractor_contract_nr_germany: str | None = None
    contractor_contract_nr_poland: str | None = None
    contractor_sstart: date | None = None
    contractor_tax_id_pl_nip: str | None = None
    contractor_photo_path: str | None = None
    created_at: datetime
    updated_at: datetime


class ContractorUpdate(BaseModel):
    contractor_name: str | None = Field(default=None, max_length=255)
    contractor_first_name: str | None = Field(default=None, max_length=255)
    contractor_company: str | None = Field(default=None, max_length=255)
    contractor_email: str | None = Field(default=None, max_length=255)
    contractor_email_alt_1: str | None = Field(default=None, max_length=255)
    contractor_email_alt_2: str | None = Field(default=None, max_length=255)
    contractor_phone: str | None = Field(default=None, max_length=64)
    contractor_street: str | None = Field(default=None, max_length=4000)
    contractor_house_number: str | None = Field(default=None, max_length=32)
    contractor_postal_code: str | None = Field(default=None, max_length=32)
    contractor_city: str | None = Field(default=None, max_length=128)
    contractor_country: str | None = Field(default=None, max_length=128)
    contractor_area: str | None = Field(default=None, max_length=4000)
    contractor_active: bool | None = None
    contractor_notes: str | None = Field(default=None, max_length=20000)
    contractor_default_hourly_rate: Decimal | None = None
    contractor_contract_nr_germany: str | None = Field(default=None, max_length=64)
    contractor_contract_nr_poland: str | None = Field(default=None, max_length=64)
    contractor_sstart: date | None = None
    contractor_tax_id_pl_nip: str | None = Field(default=None, max_length=32)


class ContractorCreate(BaseModel):
    contractor_name: str = Field(min_length=1, max_length=255)
    contractor_first_name: str | None = Field(default=None, max_length=255)
    contractor_company: str | None = Field(default=None, max_length=255)
    contractor_email: str | None = Field(default=None, max_length=255)
    contractor_email_alt_1: str | None = Field(default=None, max_length=255)
    contractor_email_alt_2: str | None = Field(default=None, max_length=255)
    contractor_phone: str | None = Field(default=None, max_length=64)
    # Full address / contract / tax fields so the create form persists everything the UI sends
    # (Pydantic silently dropped these extras before, losing address/NIP/contract data).
    contractor_street: str | None = Field(default=None, max_length=4000)
    contractor_house_number: str | None = Field(default=None, max_length=32)
    contractor_postal_code: str | None = Field(default=None, max_length=32)
    contractor_city: str | None = Field(default=None, max_length=128)
    contractor_country: str | None = Field(default=None, max_length=128)
    contractor_area: str | None = Field(default=None, max_length=4000)
    contractor_notes: str | None = Field(default=None, max_length=20000)
    contractor_default_hourly_rate: Decimal | None = None
    contractor_contract_nr_germany: str | None = Field(default=None, max_length=64)
    contractor_contract_nr_poland: str | None = Field(default=None, max_length=64)
    contractor_sstart: date | None = None
    contractor_tax_id_pl_nip: str | None = Field(default=None, max_length=32)
    contractor_active: bool = True


class ContractorOcrSuggestions(BaseModel):
    contractor_id: UUID
    sample_count: int = 0
    suggestions: dict[str, list[str]] = Field(default_factory=dict)
