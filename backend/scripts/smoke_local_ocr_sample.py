#!/usr/bin/env python3
"""Smoke: local Tesseract OCR path and text-first gate."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.local_ocr import run_local_tesseract_ocr
from app.services.ocr_fallback import run_scan_ocr_fallback, should_run_vision, text_is_usable


def test_gate_skips_when_text_usable() -> None:
    good = "Rechnung Nr. 12345 " * 12
    assert text_is_usable(good, file_size_bytes=120_000, mime_type="application/pdf", filename="r.pdf")
    gate = should_run_vision(text_original=good, file_size_bytes=120_000, mime_type="application/pdf", filename="r.pdf")
    assert gate.should_run_vision is False

    with patch("app.services.local_ocr.run_local_tesseract_ocr") as local_mock:
        with patch("app.services.text_extraction.vision_ocr_and_extract") as vision_mock:
            result = run_scan_ocr_fallback(
                b"%PDF-1.4",
                "r.pdf",
                text_original=good,
                file_size_bytes=120_000,
                mime_type="application/pdf",
            )
    assert result.skipped is True
    local_mock.assert_not_called()
    vision_mock.assert_not_called()


def test_local_ocr_graceful_without_tesseract() -> None:
    out = run_local_tesseract_ocr(b"%PDF-1.4", "scan.pdf")
    assert out.engine == "tesseract"
    # Either no pages or tesseract missing — must not raise
    assert out.error is None or out.error in {"no_pages", "pytesseract_not_installed", "tesseract_not_installed"} or "tesseract" in out.error.lower()


def main() -> int:
    test_gate_skips_when_text_usable()
    test_local_ocr_graceful_without_tesseract()
    print("smoke_local_ocr_sample: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
