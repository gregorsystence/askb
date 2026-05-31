"""Signature-status detection for contracts (final signed version).

Signal priority (deterministic, text-first):
  1. Filename ``_signed`` / ``_sig`` / ``unterschrieben`` -> strongest.
  2. Image-only PDF (no usable text layer -> OCR was required): a scanned, signed
     copy. The caller passes ``ocr_used`` (text-first invariant) so we never force OCR.
  3. OCR/text markers ``unterschrift`` / ``gez.`` / ``signiert`` / ``im auftrag`` in
     the last page region.

Returns ``signature_status`` in {signed, unsigned, unknown} + ``signature_source``.
"""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.services.matchers.contract_buzzwords import contract_signature_markers

_FILENAME_SIGNED_PATTERN = re.compile(r"(?:_signed|_sig\b|_sig[._]|unterschrieben|signiert)", re.IGNORECASE)


def detect_signature_status(
    *,
    filename: str | None,
    text: str | None,
    ocr_used: bool = False,
    db: Session | None = None,
) -> tuple[str, str | None]:
    """Return (signature_status, signature_source)."""
    name = str(filename or "")
    if _FILENAME_SIGNED_PATTERN.search(name):
        return "signed", "filename"

    body = str(text or "")
    # Image-only PDF that needed OCR == scanned copy. A text-layer document is the
    # editable/unsigned version: every contract template carries an "Unterschrift" line,
    # so a marker hit alone (without OCR/filename) must NOT flag it as signed.
    tail = body[-1500:].lower() if body else ""
    markers = contract_signature_markers(db)
    marker_hit = any(m in tail for m in markers)

    if ocr_used and marker_hit:
        return "signed", "image_only_ocr_marker"
    if ocr_used:
        # Scanned document but no readable signature marker: cannot prove signed.
        return "unknown", "image_only"
    if body.strip():
        return "unsigned", "text_no_marker"
    return "unknown", None


__all__ = ["detect_signature_status"]
