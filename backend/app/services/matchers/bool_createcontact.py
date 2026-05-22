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


def _clean_name_token(value: str | None) -> str | None:
    text = str(value or "").strip().strip(",.;")
    return text or None


def parse_name_from_email(email: str | None) -> tuple[str | None, str | None]:
    """Return (first_name, last_name) parsed from email local part."""
    raw = str(email or "").strip().lower()
    if "@" not in raw:
        return None, None
    local = raw.split("@", 1)[0]
    match = _EMAIL_LOCAL_PATTERN.match(local)
    if not match:
        return None, _clean_name_token(local)
    first_raw, second_raw, third_raw = match.groups()
    if third_raw:
        return _proper_case(first_raw), _proper_case(f"{second_raw} {third_raw}")
    return _proper_case(first_raw), _proper_case(second_raw)


def split_display_name(value: str | None) -> tuple[str | None, str | None]:
    """Return (first_name, last_name) from display/signature text."""
    text = (value or "").strip()
    if not text:
        return None, None
    if "," in text:
        left, right = [part.strip(" ,.;") for part in text.split(",", 1)]
        if left and right:
            return _proper_case(right), _proper_case(left)
        if left:
            text = left
    parts = [_clean_name_token(p) for p in re.split(r"\s+", text) if _clean_name_token(p)]
    if not parts:
        return None, None
    if len(parts) == 1:
        return None, _proper_case(parts[0])
    return _proper_case(" ".join(parts[:-1])), _proper_case(parts[-1])


def resolve_contact_name_fields(
    *,
    sender_email: str | None = None,
    sender_name: str | None = None,
) -> tuple[str | None, str | None]:
    """Return (first_name, last_name) using display-name and email-local heuristics."""
    first_name, last_name = split_display_name(sender_name)
    email_first, email_last = parse_name_from_email(sender_email)
    if not last_name:
        last_name = email_last
    if not first_name:
        first_name = email_first
    return _clean_name_token(first_name), _clean_name_token(last_name)


def evaluate_contact_prefill(
    *,
    contact_kind: str,
    sender_email: str | None = None,
    sender_name: str | None = None,
) -> Decision:
    decision = Decision(doc_type_code=f"contact_{contact_kind}")
    first_name, last_name = resolve_contact_name_fields(
        sender_email=sender_email,
        sender_name=sender_name,
    )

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


__all__ = ["evaluate_contact_prefill", "parse_name_from_email", "resolve_contact_name_fields", "split_display_name"]
