"""OCR / Vision fallback helpers.

mailstage-master-konsolidiert OCR policy
----------------------------------------

- TextRead first: PDF/Office text layer extraction owns the primary path.
- Local Tesseract OCR when text layer is missing/unusable.
- Vision/OCR is invoked ONLY when local OCR did not yield usable text.
- This module exposes the contract decision (should_run_vision) and the
  auditable scan-OCR entry point ``run_scan_ocr_fallback``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.services.text_extraction import translate_to_german, vision_ocr_and_extract

_TEXT_STUB_MARKERS = (
    "(kompletne dane z dokumentu)",
    "(complete data from document)",
    "kompletne dane z dokumentu",
)

# Structural markers that indicate actual document content (not a signature overlay).
# Used by _is_signature_only_text() below.
_SIGNATURE_STRUCTURAL_CONTENT = (
    "anmeldung", "abmeldung", "stundenzettel", "monatsübersicht",
    "kommt", "geht", "rechnung", "faktura", "bestellung",
    "datum:", "summe", "netto", "brutto",
)


def _is_signature_only_text(text: str) -> bool:
    """Return True when the extracted text consists almost entirely of PDF digital-signature
    overlay blocks and contains no real document content.

    Acrobat/Adobe signature panels produce repeated blocks like:
        "Digital signiert von Maik Pokryfke / DN: cn=... / Datum: 2026.04.02 ..."
    These are long enough to pass the length gate but carry zero domain information.
    Returning True causes text_is_usable() to return False → Vision OCR is triggered.
    """
    low = text.lower()
    sig_count = low.count("digital signiert")
    if sig_count < 3:
        return False
    # If the text also contains real content markers it is not signature-only.
    if any(m in low for m in _SIGNATURE_STRUCTURAL_CONTENT):
        return False
    return True

_PDF_NAME_TOKEN = re.compile(r"/(?:\d+|[A-Za-z][\w]*)")
_REAL_WORD = re.compile(
    r"\b[A-Za-zÄÖÜäöüßąćęłńóśźżĄĆĘŁŃÓŚŹŻ]{4,}\b",
)
_INVOICE_HINT = re.compile(
    r"\b("
    r"rechnung|invoice|faktura|faktury|netto|brutto|vat|ust|nip|ksef|"
    r"amount|betrag|total|summe|nabywca|sprzedawca|faktura\s*vat"
    r")\b",
    re.IGNORECASE,
)


def _ocr_text_has_readable_words(text: str, min_density: float = 2.0) -> bool:
    """Return True when Tesseract output contains enough real words to be usable.

    min_density = minimum number of ≥4-char recognisable words per 500 characters.
    Short texts (< 80 chars) are trusted as-is; long texts with near-zero word
    density are treated as rotated-scan garbage and should trigger Vision retry.
    """
    sample = str(text or "").strip()
    if not sample:
        return False
    if len(sample) < 80:
        return True
    word_count = len(_REAL_WORD.findall(sample[:4000]))
    density = word_count / (len(sample[:4000]) / 500)
    return density >= min_density


@dataclass(slots=True)
class FallbackDecision:
    should_run_vision: bool
    reason_code: str
    text_was_available: bool


@dataclass(slots=True)
class ScanOcrResult:
    ocr_text: str = ""
    translation_de: str | None = None
    flags: list[str] = field(default_factory=list)
    skipped: bool = False
    skip_reason: str | None = None
    local_used: bool = False
    vision_used: bool = False
    ocr_engine: str | None = None
    error: str | None = None
    vision_metadata: Any | None = None
    derived_contact: dict[str, Any] | None = None
    derived_contact_flags: list[str] = field(default_factory=list)
    used_fallback: bool = False


def resolve_attachment_ocr_engine(flags: list[str]) -> str:
    """Single resolver for which engine produced attachment text."""
    tokens = [str(f or "").strip() for f in list(flags or []) if str(f or "").strip()]
    if any(t.startswith("cache_hit:") for t in tokens):
        return "cache"
    if "spreadsheet_text_from_cells" in tokens:
        return "spreadsheet"
    if "vision_skipped_text_present" in tokens and "pdf_textlayer_detected" in tokens:
        return "pdf_textlayer"
    if "vision_skipped_after_local_ocr" in tokens or "local_ocr_success" in tokens:
        return "tesseract"
    if "vision_attempted_text_missing" in tokens or any(t.startswith("vision_error:") for t in tokens):
        if "local_ocr_success" in tokens and not any(t.startswith("vision_error:") for t in tokens):
            return "tesseract"
        return "vision"
    if "pdf_textlayer_detected" in tokens:
        return "pdf_textlayer"
    if any(t.startswith("vision_gate:text_available") for t in tokens):
        return "pdf_textlayer"
    if "vision_disabled" in tokens:
        return "tesseract" if "local_ocr_success" in tokens else "none"
    return "none"


def ocr_engine_label(engine: str | None) -> str:
    labels = {
        "pdf_textlayer": "PDF-Textlayer",
        "tesseract": "Tesseract (lokal)",
        "vision": "GPT-Vision (OpenAI)",
        "cache": "OCR-Cache",
        "spreadsheet": "Tabellen-Extraktion",
        "none": "—",
    }
    return labels.get(str(engine or "").strip(), str(engine or "—"))


def pdf_textlayer_looks_garbled(text: str | None) -> bool:
    """Detect pypdf glyph/name garbage (KSeF/custom-font PDFs with broken ToUnicode)."""
    sample = str(text or "").strip()
    if len(sample) < 120:
        return False
    window = sample[:12000]
    pdf_names = len(_PDF_NAME_TOKEN.findall(window))
    if pdf_names < 25:
        return False
    real_words = len(_REAL_WORD.findall(window))
    if real_words >= 25:
        return False
    if _INVOICE_HINT.search(window) and real_words >= 8:
        return False
    if pdf_names >= 40 and real_words < 15:
        return True
    return pdf_names / max(real_words, 1) >= 6.0


def text_is_usable(
    text: str | None,
    *,
    text_german: str | None = None,
    file_size_bytes: int | None = None,
    mime_type: str | None = None,
    filename: str | None = None,
) -> bool:
    """Return True when extracted text is sufficient to skip Vision/OCR."""
    candidate = str(text or "").strip() or str(text_german or "").strip()
    if not candidate:
        return False
    low = candidate.lower()
    if any(marker in low for marker in _TEXT_STUB_MARKERS):
        return False
    if _is_signature_only_text(candidate):
        return False
    if pdf_textlayer_looks_garbled(candidate):
        return False
    if "..." in candidate and len(candidate) < 400:
        return False

    name_low = str(filename or "").lower()
    mime_low = str(mime_type or "").lower()
    is_pdf = name_low.endswith(".pdf") or "pdf" in mime_low
    size = int(file_size_bytes or 0)
    min_len = 20
    if is_pdf and size >= 50_000:
        min_len = 120
    elif is_pdf and size >= 10_000:
        min_len = 80
    return len(candidate) >= min_len


def should_run_vision(
    *,
    text_original: str | None,
    text_german: str | None = None,
    file_size_bytes: int | None = None,
    mime_type: str | None = None,
    filename: str | None = None,
) -> FallbackDecision:
    """Decide whether scan OCR (local/vision) may run for this attachment."""
    text_original_norm = str(text_original or "").strip()
    text_german_norm = str(text_german or "").strip()
    text_available = text_is_usable(
        text_original_norm,
        text_german=text_german_norm,
        file_size_bytes=file_size_bytes,
        mime_type=mime_type,
        filename=filename,
    )
    if text_available:
        return FallbackDecision(
            should_run_vision=False,
            reason_code="text_available_vision_not_required",
            text_was_available=True,
        )
    if text_original_norm or text_german_norm:
        probe = text_original_norm or text_german_norm
        reason = (
            "text_garbage_vision_fallback"
            if pdf_textlayer_looks_garbled(probe)
            else "text_unusable_vision_fallback"
        )
        return FallbackDecision(
            should_run_vision=True,
            reason_code=reason,
            text_was_available=False,
        )
    return FallbackDecision(
        should_run_vision=True,
        reason_code="text_missing_vision_fallback",
        text_was_available=False,
    )


def run_scan_ocr_fallback(
    pdf_bytes: bytes,
    filename: str,
    *,
    contractor_hint: str | None = None,
    text_original: str | None = None,
    text_german: str | None = None,
    file_size_bytes: int | None = None,
    mime_type: str | None = None,
    force_vision: bool = False,
    max_ocr_pages: int = 6,
    max_ocr_chars: int = 20000,
) -> ScanOcrResult:
    """Run local Tesseract then optional GPT-Vision when textread left no usable text.

    ``force_vision`` is an explicit per-call override (e.g. timesheet handwriting
    retry): it bypasses the text-usable gate, skips the local-OCR early return,
    and runs GPT-Vision even when ``vision_ocr_enabled`` is globally False. The
    text-first invariant for the default path is unchanged.

    ``max_ocr_pages`` / ``max_ocr_chars`` control the Tesseract pass only (Vision
    stays at its own internal limit). Raise them for multi-page machine-printed
    documents such as Tisoware monthly overviews.
    """
    from app.core.config import get_settings
    from app.services.local_ocr import run_local_tesseract_ocr

    flags: list[str] = []
    gate = should_run_vision(
        text_original=text_original,
        text_german=text_german,
        file_size_bytes=file_size_bytes,
        mime_type=mime_type,
        filename=filename,
    )
    flags.append(f"vision_gate:{gate.reason_code}")
    if pdf_textlayer_looks_garbled(str(text_original or text_german or "")):
        flags.append("pdf_textlayer_garbage")
    if force_vision:
        flags.append("force_vision_override")
    if not force_vision and not gate.should_run_vision:
        return ScanOcrResult(
            skipped=True,
            skip_reason=gate.reason_code,
            flags=flags,
            ocr_engine="pdf_textlayer",
        )

    settings = get_settings()
    extracted = ""
    translation = str(text_german or "").strip() or None
    local_used = False
    vision_used = False
    error: str | None = None
    vision_metadata = None
    derived_contact = None
    derived_contact_flags: list[str] = []
    used_fallback = False

    # On a forced Vision retry we skip Tesseract entirely (it already ran and the
    # page is handwritten/structured), going straight to GPT-Vision.
    if settings.local_ocr_enabled and not force_vision:
        flags.append("local_ocr_attempted")
        flags.append(f"local_ocr:{settings.local_ocr_langs}")
        local = run_local_tesseract_ocr(pdf_bytes, filename, max_pages=max_ocr_pages, max_chars=max_ocr_chars)
        local_used = True
        if local.error:
            flags.append(f"local_ocr_error:{str(local.error)[:80]}")
            error = local.error
        elif local.text.strip():
            extracted = local.text.strip()[:max_ocr_chars]
            if _ocr_text_has_readable_words(extracted):
                flags.append("local_ocr_success")
            else:
                flags.append("local_ocr_garbage_quality_gate")
                extracted = ""
        if text_is_usable(
            extracted,
            text_german=translation,
            file_size_bytes=file_size_bytes,
            mime_type=mime_type,
            filename=filename,
        ):
            flags.append("vision_skipped_after_local_ocr")
            if not translation:
                translation = (translate_to_german(extracted) or "")[:20000] or None
            return ScanOcrResult(
                ocr_text=extracted,
                translation_de=translation,
                flags=flags,
                local_used=local_used,
                ocr_engine="tesseract",
                error=None,
            )

    if not settings.vision_ocr_enabled and not force_vision:
        flags.append("vision_disabled")
        return ScanOcrResult(
            ocr_text=extracted,
            translation_de=translation,
            flags=flags,
            local_used=local_used,
            vision_used=False,
            ocr_engine="tesseract" if extracted.strip() else "none",
            error=error or "vision_disabled",
            used_fallback=bool(local_used and error),
        )

    flags.append("vision_attempted_text_missing")
    vision = vision_ocr_and_extract(
        pdf_bytes,
        filename or "attachment.pdf",
        contractor_hint=contractor_hint,
    )
    vision_used = True
    if vision.ocr_text_polish:
        extracted = (vision.ocr_text_polish or "")[:20000]
    if vision.translation_de:
        translation = (vision.translation_de or "")[:20000] or None
    if vision.used_fallback:
        flags.append("vision_fallback_used")
        used_fallback = True
    if vision.error:
        flags.append(f"vision_error:{str(vision.error)[:80]}")
        error = vision.error
    vision_metadata = vision.metadata
    derived_contact = vision.derived_contact
    derived_contact_flags = list(vision.derived_contact_flags or [])

    if extracted.strip() and not translation:
        translation = (translate_to_german(extracted) or "")[:20000] or None

    engine = "vision" if vision_used else ("tesseract" if local_used and extracted.strip() else "none")
    return ScanOcrResult(
        ocr_text=extracted,
        translation_de=translation,
        flags=flags,
        local_used=local_used,
        vision_used=vision_used,
        ocr_engine=engine,
        error=error,
        vision_metadata=vision_metadata,
        derived_contact=derived_contact,
        derived_contact_flags=derived_contact_flags,
        used_fallback=used_fallback,
    )


__all__ = [
    "FallbackDecision",
    "ScanOcrResult",
    "ocr_engine_label",
    "resolve_attachment_ocr_engine",
    "run_scan_ocr_fallback",
    "should_run_vision",
    "text_is_usable",
    "pdf_textlayer_looks_garbled",
    "_ocr_text_has_readable_words",
]
