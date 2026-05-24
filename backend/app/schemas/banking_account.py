"""Banking account schemas."""
from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class BankingAccountBase(BaseModel):
    owner_kind: str = Field(..., max_length=32)
    owner_id: UUID
    blz: str | None = None
    iban: str | None = None
    bic: str | None = None
    bankname: str | None = None
    account_holder_name: str | None = None
    is_active: bool = True


class BankingAccountCreate(BankingAccountBase):
    pass


class BankingAccountUpdate(BaseModel):
    blz: str | None = None
    iban: str | None = None
    bic: str | None = None
    bankname: str | None = None
    account_holder_name: str | None = None
    is_active: bool | None = None


class BankingAccountRead(BankingAccountBase):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
