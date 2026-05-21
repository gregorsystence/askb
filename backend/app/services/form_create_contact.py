"""Contact prefill service for create forms."""
from __future__ import annotations

from app.services.matchers.bool_createcontact import evaluate_contact_prefill


def build_contact_prefill(
    *,
    contact_kind: str,
    sender_email: str | None = None,
    sender_name: str | None = None,
) -> dict[str, str | None]:
    decision = evaluate_contact_prefill(
        contact_kind=contact_kind,
        sender_email=sender_email,
        sender_name=sender_name,
    )
    return {
        "first_name": decision.accepted_fields.get("first_name"),
        "last_name": decision.accepted_fields.get("last_name"),
        "email": decision.accepted_fields.get("email"),
        "required_missing": list(decision.required_missing),
        "reason_codes": [node.reason_code for node in decision.nodes],
    }


__all__ = ["build_contact_prefill"]
