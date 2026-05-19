"""Typed policy contracts for deterministic invoice finalization."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class InvoiceInputContext(BaseModel):
    document_id: str | None = None
    attachment_id: str | None = None
    stage_item_id: str | None = None
    sender_email: str | None = None
    text_original: str | None = None
    text_german: str | None = None
    language_detected: str | None = None


class InvoiceProposalSet(BaseModel):
    db_master: dict[str, Any] = Field(default_factory=dict)
    db_history: dict[str, Any] = Field(default_factory=dict)
    deterministic: dict[str, Any] = Field(default_factory=dict)
    learned: dict[str, Any] = Field(default_factory=dict)
    llm: dict[str, Any] = Field(default_factory=dict)
    typed_llm: dict[str, Any] = Field(default_factory=dict)


class PolicyFieldDecision(BaseModel):
    field: str
    value: Any = None
    accepted: bool = False
    reason_codes: list[str] = Field(default_factory=list)
    source: str = "none"


class PolicyDecision(BaseModel):
    accepted_fields: dict[str, Any] = Field(default_factory=dict)
    rejected_fields: dict[str, Any] = Field(default_factory=dict)
    field_decisions: list[PolicyFieldDecision] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)


class FinalizeContract(BaseModel):
    policy_version: str = "invoice-policy-v1"
    final_fields: dict[str, Any] = Field(default_factory=dict)
    accepted_fields: dict[str, Any] = Field(default_factory=dict)
    rejected_fields: dict[str, Any] = Field(default_factory=dict)
    rejection_reasons: dict[str, list[str]] = Field(default_factory=dict)
    blocking_reasons: list[str] = Field(default_factory=list)
    validation_flags: list[str] = Field(default_factory=list)
    required_missing: list[str] = Field(default_factory=list)
    field_status: dict[str, str] = Field(default_factory=dict)
    logical_complete_count: int = 0
    logical_complete_total: int = 0
    finalize_contract_complete: bool = False

