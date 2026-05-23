"""Shared types for modular commit/submit engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

CommitScope = Literal["stage", "committed", "sharepoint"]


@dataclass(slots=True)
class CommitTarget:
    scope: CommitScope
    owner_kind: str | None = None
    owner_id: UUID | None = None
    file_path: str | None = None
    original_filename: str | None = None
    mime_type: str | None = None
    size_bytes: int | None = None
    content_hash: str | None = None
    ocr_text: str | None = None
    source: str = "email"
    notes: str | None = None
    stage_item: Any | None = None
    stage_attachment: Any | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class CommitResult:
    status: str
    document_id: UUID | None = None
    message: str | None = None
    skipped: bool = False
    details: dict[str, Any] = field(default_factory=dict)


__all__ = ["CommitResult", "CommitScope", "CommitTarget"]
