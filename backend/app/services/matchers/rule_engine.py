"""Data-driven matching rules engine."""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.matching_rule import MatchingRule


def apply_matching_rules(db: Session, *, context: dict[str, Any]) -> dict[str, Any] | None:
    rules = db.execute(
        select(MatchingRule)
        .where(MatchingRule.is_active.is_(True), MatchingRule.deleted_at.is_(None))
        .order_by(MatchingRule.priority.asc(), MatchingRule.created_at.asc())
    ).scalars().all()
    for rule in rules:
        if _matches(rule.conditions or {}, context):
            return dict(rule.actions or {})
    return None


def _matches(conditions: dict[str, Any], context: dict[str, Any]) -> bool:
    for key, expected in conditions.items():
        if key == "sender_email":
            if str(context.get("sender_email") or "").lower() != str(expected).lower():
                return False
        elif key == "subject_contains":
            if str(expected).lower() not in str(context.get("subject") or "").lower():
                return False
        elif key == "subject_matches":
            if not re.search(str(expected), str(context.get("subject") or ""), re.IGNORECASE):
                return False
        elif key == "has_attachment":
            if bool(context.get("has_attachments")) != bool(expected):
                return False
        else:
            if context.get(key) != expected:
                return False
    return True


def learn_from_correction(
    db: Session,
    *,
    rule_type: str,
    conditions: dict[str, Any],
    actions: dict[str, Any],
    source: str = "learned",
) -> MatchingRule:
    row = MatchingRule(
        rule_type=rule_type,
        conditions=conditions,
        actions=actions,
        source=source,
        is_active=True,
    )
    db.add(row)
    db.flush()
    return row
