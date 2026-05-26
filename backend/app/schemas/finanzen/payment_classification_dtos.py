"""Payment classification DTOs: Abgleich / Entscheidung / Ziel."""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore")


class PaymentCandidateDTO(_Base):
    kind: str = ""
    id: str = ""
    label: str = ""
    score: float = 0.0
    source: str = ""
    bank_account_id: str | None = None
    invoice_id: str | None = None
    invoice_nr: str | None = None
    reference: str | None = None


class PaymentAbgleichDTO(_Base):
    version: int = 1
    captured_at: str | None = None
    text_fingerprint: str | None = None
    text_blob: str | None = None
    bb_external_id: str | None = None
    counterparty_name: str | None = None
    counterparty_iban: str | None = None
    purpose: str | None = None
    account_holder_name: str | None = None
    bank_candidates: list[PaymentCandidateDTO] = Field(default_factory=list)
    entity_candidates: list[PaymentCandidateDTO] = Field(default_factory=list)
    invoice_candidates: list[PaymentCandidateDTO] = Field(default_factory=list)


class PaymentEntscheidungDTO(_Base):
    entity_kind: str | None = None
    entity_id: str | None = None
    entity_label: str | None = None
    bank_account_id: str | None = None
    invoice_id: str | None = None
    invoice_nr_extracted: str | None = None
    invoice_match_confidence: float | None = None
    match_source: str | None = None
    match_score: float | None = None
    matching_status: str = "unmatched"
    commit_eligible: bool = False
    review_complete: bool = False
    manual_override: bool = False
    match_candidates: list[PaymentCandidateDTO] = Field(default_factory=list)
    suggested_bank_account: dict[str, Any] | None = None
    field_signals: dict[str, Any] = Field(default_factory=dict)
    blocking_reasons: list[str] = Field(default_factory=list)
    invoice_entity_conflict: bool = False


class PaymentZielDTO(_Base):
    stage_item_id: str
    booking_date: str | None = None
    value_date: str | None = None
    amount: Decimal | None = None
    currency: str = "EUR"
    direction: str | None = None
    counterparty_name: str | None = None
    counterparty_iban: str | None = None
    purpose: str | None = None
    entity_kind: str | None = None
    entity_id: str | None = None
    entity_label: str | None = None
    bank_account_id: str | None = None
    invoice_id: str | None = None
    invoice_nr_extracted: str | None = None
    bb_posting_account: str | None = None
    bb_external_id: str | None = None
    commit_eligible: bool = False
    blocking_reasons: list[str] = Field(default_factory=list)


class PaymentClassificationBundleDTO(_Base):
    abgleich: PaymentAbgleichDTO
    entscheidung: PaymentEntscheidungDTO
    ziel: PaymentZielDTO
    matching_reasons: dict[str, Any] = Field(default_factory=dict)
    payment_matching_preview: dict[str, Any] | None = None
