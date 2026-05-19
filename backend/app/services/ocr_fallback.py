"""OCR / Vision fallback helpers.

mailstage-master-konsolidiert OCR policy
----------------------------------------

- TextRead first: PDF/Office text layer extraction owns the primary path.
- Vision/OCR is invoked ONLY when the text layer is missing or empty.
- This module exposes the contract decision (should_run_vision) and a thin
  pass-through wrapper around the existing text/vision extraction primitives
  in :mod:`app.services.text_extraction`. Heavy lifting stays in
  :mod:`app.services.text_extraction` so we do not duplicate logic; this
  module exists to enforce the no-text-only invocation rule and provide a
  single, auditable invocation point.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class FallbackDecision:
    should_run_vision: bool
    reason_code: str
    text_was_available: bool


def should_run_vision(*, text_original: str | None, text_german: str | None = None) -> FallbackDecision:
    """Decide whether the vision fallback may run for this attachment.

    Rule (mailstage-ocr-only-when-no-text):
        Vision/OCR must only be invoked when both the original text and the
        translated text are missing/empty.
    """
    text_original_norm = str(text_original or "").strip()
    text_german_norm = str(text_german or "").strip()
    text_available = bool(text_original_norm or text_german_norm)
    if text_available:
        return FallbackDecision(
            should_run_vision=False,
            reason_code="text_available_vision_not_required",
            text_was_available=True,
        )
    return FallbackDecision(
        should_run_vision=True,
        reason_code="text_missing_vision_fallback",
        text_was_available=False,
    )


__all__ = ["FallbackDecision", "should_run_vision"]
