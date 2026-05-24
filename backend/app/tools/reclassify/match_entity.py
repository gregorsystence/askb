"""Step 2: entity / prematch resolution for reclassification."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.services.matchers.email_bool import choose_identity_candidate, resolve_identity_candidates


@dataclass(slots=True)
class MatchEntityResult:
    entity_kind: str | None
    prematch_entity_id: str | None
    prematch_label: str | None
    matching_status: str
    prematch_confidence: float | None
    prematch_reason: str | None
    candidates: list[dict[str, Any]]
    conflict: bool = False


def match_entity_for_reclassification(
    db: Session,
    *,
    sender_email: str | None,
    sender_name: str | None,
    subject: str | None,
    body_preview: str | None,
    attachment_names: list[str],
    entity_kind_override: str | None = None,
    prematch_entity_id_override: str | None = None,
    prematch_label_override: str | None = None,
) -> MatchEntityResult:
    if prematch_entity_id_override:
        return MatchEntityResult(
            entity_kind=entity_kind_override,
            prematch_entity_id=str(prematch_entity_id_override).strip() or None,
            prematch_label=prematch_label_override,
            matching_status="matched",
            prematch_confidence=1.0,
            prematch_reason="manual_override",
            candidates=[],
            conflict=False,
        )

    candidates = resolve_identity_candidates(
        db,
        sender_email=sender_email,
        sender_name=sender_name,
        subject=subject,
        body_preview=body_preview,
        signature_text=None,
        attachment_names=attachment_names,
    )
    best, conflict = choose_identity_candidate(
        candidates,
        subject=subject,
        attachment_names=attachment_names,
        db=db,
        probe_email=str(sender_email or "").strip().lower() or None,
        body_preview=body_preview,
    )
    if conflict:
        return MatchEntityResult(
            entity_kind=entity_kind_override,
            prematch_entity_id=None,
            prematch_label=None,
            matching_status="needs_review",
            prematch_confidence=None,
            prematch_reason="identity_conflict",
            candidates=candidates[:10],
            conflict=True,
        )
    if best is None:
        return MatchEntityResult(
            entity_kind=entity_kind_override or "unknown",
            prematch_entity_id=None,
            prematch_label=None,
            matching_status="unmatched",
            prematch_confidence=None,
            prematch_reason="identity_not_found",
            candidates=candidates[:10],
            conflict=False,
        )
    return MatchEntityResult(
        entity_kind=entity_kind_override or str(best.get("kind") or "unknown"),
        prematch_entity_id=str(best.get("entity_id") or "").strip() or None,
        prematch_label=str(best.get("label") or "").strip() or None,
        matching_status="matched",
        prematch_confidence=float(best.get("score") or 0.0),
        prematch_reason=str(best.get("reason") or "identity_resolved"),
        candidates=candidates[:10],
        conflict=False,
    )
