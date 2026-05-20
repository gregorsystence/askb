"""Unified PDF text read for classification pipelines.

Text layer (pypdf) always runs first. Vision/OCR only when both original and
German text are empty (mailstage-ocr-only-when-no-text invariant).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.services.ocr_fallback import should_run_vision
from app.services.text_extraction import (
    extract_text_from_pdf_bytes,
    translate_to_german,
    vision_ocr_and_extract,
)


@dataclass(slots=True)
class PdfReadResult:
    text_original: str
    text_german: str | None
    read_source: str  # pdf_textlayer | vision_ocr | empty
    vision_used: bool
    vision_reason: str
    flags: list[str] = field(default_factory=list)
    vision_error: str | None = None
    vision_used_fallback: bool = False
    derived_contact: dict | None = None
    derived_contact_flags: list[str] = field(default_factory=list)
    vision_metadata: object | None = None


def read_pdf_for_classification(
    *,
    pdf_bytes: bytes,
    filename: str,
    contractor_hint: str | None = None,
    max_chars: int = 20000,
) -> PdfReadResult:
    """Read PDF text for downstream classification/matching (not heuristics)."""
    flags: list[str] = []
    text_original = (extract_text_from_pdf_bytes(pdf_bytes) or "")[:max_chars]
    text_german: str | None = None

    if text_original.strip():
        flags.append("pdf_textlayer_detected")
        flags.append("vision_skipped_text_present")
        text_german = translate_to_german(text_original)
        return PdfReadResult(
            text_original=text_original,
            text_german=(text_german or "")[:max_chars] or None,
            read_source="pdf_textlayer",
            vision_used=False,
            vision_reason="text_available_vision_not_required",
            flags=flags,
        )

    vision_gate = should_run_vision(text_original=text_original, text_german=text_german)
    flags.append(f"vision_gate:{vision_gate.reason_code}")

    if not vision_gate.should_run_vision:
        return PdfReadResult(
            text_original=text_original,
            text_german=text_german,
            read_source="empty",
            vision_used=False,
            vision_reason=vision_gate.reason_code,
            flags=flags,
        )

    flags.append("vision_attempted_text_missing")
    vision = vision_ocr_and_extract(
        pdf_bytes,
        filename or "attachment.pdf",
        contractor_hint=contractor_hint,
    )
    text_original = (vision.ocr_text_polish or "")[:max_chars]
    text_german = (vision.translation_de or "")[:max_chars] or None
    if vision.used_fallback:
        flags.append("vision_fallback_used")
    if vision.error:
        flags.append(f"vision_error:{str(vision.error)[:80]}")
    if not text_german and text_original.strip():
        text_german = translate_to_german(text_original)

    read_source = "vision_ocr" if text_original.strip() else "empty"
    return PdfReadResult(
        text_original=text_original,
        text_german=(text_german or "")[:max_chars] or None,
        read_source=read_source,
        vision_used=True,
        vision_reason=vision_gate.reason_code,
        flags=flags,
        vision_error=vision.error,
        vision_used_fallback=bool(vision.used_fallback),
        derived_contact=vision.derived_contact,
        derived_contact_flags=list(vision.derived_contact_flags or []),
        vision_metadata=vision.metadata,
    )


__all__ = ["PdfReadResult", "read_pdf_for_classification"]
