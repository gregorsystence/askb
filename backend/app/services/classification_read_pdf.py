"""Unified PDF text read for classification pipelines.

Text layer (pypdf) always runs first. Local Tesseract then Vision/OCR only when
both original and German text are empty/unusable (mailstage-ocr-only-when-no-text).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.services.ocr_fallback import (
    pdf_textlayer_looks_garbled,
    run_scan_ocr_fallback,
    should_run_vision,
    text_is_usable,
)
from app.services.text_extraction import (
    extract_text_from_pdf_bytes,
    translate_to_german,
)


@dataclass(slots=True)
class PdfReadResult:
    text_original: str
    text_german: str | None
    read_source: str  # pdf_textlayer | local_ocr | vision_ocr | empty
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

    if pdf_textlayer_looks_garbled(text_original):
        flags.append("pdf_textlayer_garbage")

    if text_is_usable(
        text_original,
        file_size_bytes=len(pdf_bytes),
        mime_type="application/pdf",
        filename=filename,
    ):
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

    scan = run_scan_ocr_fallback(
        pdf_bytes,
        filename or "attachment.pdf",
        contractor_hint=contractor_hint,
        text_original=text_original,
        text_german=text_german,
        file_size_bytes=len(pdf_bytes),
        mime_type="application/pdf",
    )
    flags.extend(list(scan.flags or []))
    text_original = (scan.ocr_text or "")[:max_chars]
    text_german = (scan.translation_de or "")[:max_chars] or None
    if scan.used_fallback:
        flags.append("vision_fallback_used")
    if scan.error and not text_original.strip():
        flags.append(f"vision_error:{str(scan.error)[:80]}")
    if not text_german and text_original.strip():
        text_german = translate_to_german(text_original)

    if text_original.strip():
        if scan.local_used and not scan.vision_used:
            read_source = "local_ocr"
        elif scan.vision_used:
            read_source = "vision_ocr"
        else:
            read_source = "local_ocr"
    else:
        read_source = "empty"

    return PdfReadResult(
        text_original=text_original,
        text_german=(text_german or "")[:max_chars] or None,
        read_source=read_source,
        vision_used=bool(scan.vision_used),
        vision_reason=str(scan.skip_reason or flags[-1] if flags else "scan_ocr"),
        flags=flags,
        vision_error=scan.error,
        vision_used_fallback=bool(scan.used_fallback),
        derived_contact=scan.derived_contact,
        derived_contact_flags=list(scan.derived_contact_flags or []),
        vision_metadata=scan.vision_metadata,
    )


__all__ = ["PdfReadResult", "read_pdf_for_classification"]
