"""Pydantic schemas for reclassification API."""
from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class ReclassificationRequest(BaseModel):
    scope: Literal["stage-attachment", "committed-document"]
    target_id: UUID
    document_type_code: str
    entity_kind: str | None = None
    prematch_entity_id: UUID | None = None
    prematch_label: str | None = None
    prematch_contact_id: UUID | None = None
    mail_classification: str | None = None
    fields: dict[str, Any] = Field(default_factory=dict)

    @field_validator("prematch_entity_id", mode="before")
    @classmethod
    def _empty_prematch_entity_id_to_none(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("prematch_label", mode="before")
    @classmethod
    def _empty_prematch_label_to_none(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value

    @field_validator("prematch_contact_id", mode="before")
    @classmethod
    def _empty_prematch_contact_id_to_none(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("mail_classification", mode="before")
    @classmethod
    def _empty_mail_classification_to_none(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value


class ReclassificationBatchRequest(BaseModel):
    items: list[ReclassificationRequest]
    mode: Literal["preview", "apply"] = "preview"


class ReclassificationStepRead(BaseModel):
    text_original: str = ""
    text_german: str | None = None
    read_source: str = ""
    cache_hit: bool = False
    entity_kind: str | None = None
    prematch_entity_id: str | None = None
    prematch_label: str | None = None
    prematch_contact_id: str | None = None
    mail_classification: str | None = None
    matching_status: str | None = None
    prematch_confidence: float | None = None
    candidates: list[dict[str, Any]] = Field(default_factory=list)
    accepted_fields: dict[str, Any] = Field(default_factory=dict)
    field_meta: dict[str, Any] = Field(default_factory=dict)
    required_missing: list[str] = Field(default_factory=list)
    blocking_reasons: list[str] = Field(default_factory=list)
    validation_flags: list[str] = Field(default_factory=list)
    field_schema: list[dict[str, Any]] = Field(default_factory=list)
    fillable_count: int = 0
    fillable_total: int = 0
    classification_source: str = ""
    commit_eligible: bool = False
    llm_used: bool = False
    llm_revalidated: bool = False


class ReclassificationResponse(BaseModel):
    ok: bool = True
    scope: str
    target_id: str
    document_type_code: str
    mode: str
    steps: ReclassificationStepRead
    apply_result: dict[str, Any] | None = None


class ReclassificationBatchResponse(BaseModel):
    ok: bool = True
    mode: str
    processed: int
    failed: int
    results: list[ReclassificationResponse | dict[str, Any]] = Field(default_factory=list)
