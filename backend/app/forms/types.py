"""Shared form contracts for modular submit engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


FormFieldType = Literal[
    "text",
    "number",
    "money",
    "percent",
    "boolean",
    "date",
    "select",
    "lines",
    "readonly",
]


@dataclass(frozen=True)
class FormField:
    key: str
    label_de: str
    type: FormFieldType = "text"
    required: bool = False
    db_table: str | None = None
    db_column: str | None = None


@dataclass
class FormValidation:
    valid: bool
    errors: dict[str, str] = field(default_factory=dict)
    warnings: dict[str, str] = field(default_factory=dict)


@dataclass
class CommitStep:
    handler: str
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class SubmitPlan:
    form_code: str
    steps: list[CommitStep] = field(default_factory=list)


@dataclass
class FormContext:
    scope: str
    target_id: str | None = None
    doc_type_code: str | None = None
    entity_kind: str | None = None
    prematch_entity_id: str | None = None
    attachment_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class FormModule:
    form_code: str
    fields: list[FormField]
    validate: Any
    build_prefill: Any
    build_submit_plan: Any
