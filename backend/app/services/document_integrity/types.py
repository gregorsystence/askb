"""Types for document integrity / archive duplicate detection."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class IntegrityClass(StrEnum):
    exact_duplicate = "exact_duplicate"
    content_match = "content_match"
    version_lineage = "version_lineage"
    unique = "unique"


class FindingKind(StrEnum):
    hash_dup = "hash_dup"
    content_dup = "content_dup"
    version_group = "version_group"
    orphan = "orphan"
    hash_mismatch = "hash_mismatch"
    missing_file = "missing_file"


class ScanMode(StrEnum):
    full = "full"
    delta = "delta"


class ScanRunStatus(StrEnum):
    running = "running"
    done = "done"
    failed = "failed"


@dataclass
class FilePresence:
    path: str | None
    exists: bool
    hash_verified: bool | None = None
    actual_hash: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "exists": self.exists,
            "hash_verified": self.hash_verified,
            "actual_hash": self.actual_hash,
        }


@dataclass
class IntegrityMatch:
    storage_table: str
    row_id: str
    content_hash: str | None
    invoice_nr: str | None = None
    invoice_date: str | None = None
    sender_type: str | None = None
    sender_reference_id: str | None = None
    file_path: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "storage_table": self.storage_table,
            "row_id": self.row_id,
            "content_hash": self.content_hash,
            "invoice_nr": self.invoice_nr,
            "invoice_date": self.invoice_date,
            "sender_type": self.sender_type,
            "sender_reference_id": self.sender_reference_id,
            "file_path": self.file_path,
            **self.extra,
        }


@dataclass
class IntegrityResult:
    integrity_class: IntegrityClass
    content_hash: str
    hash_matches: list[IntegrityMatch] = field(default_factory=list)
    content_matches: list[IntegrityMatch] = field(default_factory=list)
    version_group_id: str | None = None
    is_correction: bool = False
    file_presence: FilePresence | None = None
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "integrity_class": self.integrity_class.value,
            "content_hash": self.content_hash,
            "hash_matches": [m.as_dict() for m in self.hash_matches],
            "content_matches": [m.as_dict() for m in self.content_matches],
            "version_group_id": self.version_group_id,
            "is_correction": self.is_correction,
            "file_presence": self.file_presence.as_dict() if self.file_presence else None,
            "reasons": self.reasons,
        }
