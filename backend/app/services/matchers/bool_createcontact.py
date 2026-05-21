"""Contact creation Bool/heuristic matcher."""
from __future__ import annotations

import re
import unicodedata

from app.services.matchers.types import Decision, InputContext

_EMAIL_LOCAL_PATTERN = re.compile(
    r"^([a-z0-9]+)[._-]([a-z0-9]+)(?:[._-]([a-z0-9]+))?$",
    re.IGNORECASE,
)


def _proper_case(value: str) -> str:
    return value[:1].upper() + value[1:].lower() if value else value


def parse_name_from_email(email: str | None) -> tuple[str | None, str | None]:
    raw = str(email or "").strip().lower()
    if "@" not in raw:
        return None, None
    local = raw.split("@", 1)[0]
    match = _EMAIL_LOCAL_PATTERN.match(local)
    if not match:
        return None, local[:255] if local else None
    first_raw, second_raw, third_raw = match.groups()
    if third_raw:
        return _proper_case(first_raw), _proper_case(f"{second_raw} {third_raw}")
    return _proper_case(first_raw), _proper_case(second_raw)


def split_display_name(value: str | None) -> tuple[str | None, str | None]:
    text = (value or "").strip()
    if not text:
        return None, None
    parts = [p for p in re.split(r"\s+", text) if p]
    if len(parts) == 1:
        return None, parts[0]
    return " ".join(parts[:-1]), parts[-1]


def evaluate_contact_prefill(
    *,
    contact_kind: str,
    sender_email: str | None = None,
    sender_name: str | None = None,
) -> Decision:
    decision = Decision(doc_type_code=f"contact_{contact_kind}")
    first_name, last_name = split_display_name(sender_name)
    if not last_name:
        email_first, email_last = parse_name_from_email(sender_email)
        first_name = first_name or email_first
        last_name = email_last

    decision.add_node(
        name="last_name_present",
        value=bool(last_name),
        reason_code="last_name_ok" if last_name else "last_name_missing",
        confidence=0.8 if last_name else 0.0,
        detail=last_name,
    )
    if last_name:
        decision.accepted_fields["last_name"] = last_name
    if first_name:
        decision.accepted_fields["first_name"] = first_name
    if sender_email:
        decision.accepted_fields["email"] = str(sender_email).strip().lower()

    if not last_name:
        decision.required_missing.append("last_name")

    return decision


__all__ = ["evaluate_contact_prefill", "parse_name_from_email", "split_display_name"]
