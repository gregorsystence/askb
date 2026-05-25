"""Detect correction/version signals vs true duplicates."""
from __future__ import annotations

from typing import Any

from app.services.matchers.invoice_bool import detect_invoice_correction
from app.services.matchers.invoice_duplicate_bool import _content_diff_score


def is_correction_candidate(
    *,
    subject: str | None = None,
    filename: str | None = None,
    text: str | None = None,
    candidate: dict[str, Any] | None = None,
    peers: list[dict[str, Any]] | None = None,
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    is_corr, hits = detect_invoice_correction(
        subject=subject or "",
        filename=filename or "",
        text=text or "",
    )
    if is_corr:
        reasons.append("correction_buzzword")
        reasons.extend(hits[:5])
    if candidate and peers:
        for peer in peers:
            diff = _content_diff_score(candidate, peer)
            if diff > 0:
                reasons.append("content_diff")
                break
    return bool(reasons), reasons
