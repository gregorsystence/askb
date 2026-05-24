"""Shadow dual-run for matching rules — legacy authoritative until HM-Checkpoint."""
from __future__ import annotations

import logging
from typing import Any, Callable

from sqlalchemy.orm import Session

from app.services.matchers.rule_engine import apply_matching_rules

logger = logging.getLogger(__name__)


def apply_matching_rules_shadow(
    db: Session,
    *,
    context: dict[str, Any],
    legacy_decision: dict[str, Any] | None,
    legacy_builder: Callable[[], dict[str, Any] | None] | None = None,
) -> dict[str, Any] | None:
    """Run DB rules in shadow; return legacy decision (authoritative)."""
    if legacy_decision is None and legacy_builder is not None:
        legacy_decision = legacy_builder()
    try:
        db_decision = apply_matching_rules(db, context=context)
    except Exception as exc:
        logger.warning("heuristic_parity_db_error", extra={"error": str(exc)})
        return legacy_decision
    if db_decision and legacy_decision and db_decision != legacy_decision:
        logger.warning(
            "heuristic_parity_mismatch",
            extra={"legacy": legacy_decision, "db_mirror": db_decision, "context_keys": sorted(context.keys())},
        )
    return legacy_decision
