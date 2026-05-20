"""Shared types for BuchhaltungsButler sync actions."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID


@dataclass
class DerivedStatus:
    bb_present: bool | None = None
    bb_external_id: str | None = None
    bb_paid: bool | None = None
    bb_posting_account_remote: str | None = None
    bb_posting_account_set: bool | None = None
    bb_match_confidence: str | None = None
    summary_de: str = ""
    matches: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "bb_present": self.bb_present,
            "bb_external_id": self.bb_external_id,
            "bb_paid": self.bb_paid,
            "bb_posting_account_remote": self.bb_posting_account_remote,
            "bb_posting_account_set": self.bb_posting_account_set,
            "bb_match_confidence": self.bb_match_confidence,
            "summary_de": self.summary_de,
            "matches": self.matches,
        }


@dataclass
class SyncActionResult:
    ok: bool
    action: str
    invoice_id: UUID
    dry_run: bool = False
    request: dict[str, Any] = field(default_factory=dict)
    response: dict[str, Any] | None = None
    derived: DerivedStatus = field(default_factory=DerivedStatus)
    persisted_fields: list[str] = field(default_factory=list)
    error: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "action": self.action,
            "invoice_id": str(self.invoice_id),
            "dry_run": self.dry_run,
            "request": self.request,
            "response": self.response,
            "derived": self.derived.as_dict(),
            "persisted_fields": self.persisted_fields,
            "error": self.error,
        }
