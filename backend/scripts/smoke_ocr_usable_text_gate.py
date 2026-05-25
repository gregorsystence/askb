#!/usr/bin/env python3
"""Smoke: unusable stub/hash cache must not skip OCR on scanned PDFs."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.ocr_fallback import run_scan_ocr_fallback, should_run_vision, text_is_usable


def main() -> int:
    stub = "Zaświadczenie o ustawodawstwie dotyczący... (kompletne dane z dokumentu)"
    assert not text_is_usable(stub, file_size_bytes=775_000, mime_type="application/pdf", filename="a1.pdf")
    gate = should_run_vision(
        text_original=stub,
        file_size_bytes=775_000,
        mime_type="application/pdf",
        filename="a1.pdf",
    )
    assert gate.should_run_vision is True
    assert gate.reason_code == "text_unusable_vision_fallback"

    good = "Zaświadczenie o ustawodawstwie dotyczącem zabezpieczenia społecznego " * 5
    assert text_is_usable(good, file_size_bytes=775_000, mime_type="application/pdf", filename="a1.pdf")
    gate2 = should_run_vision(text_original=good, file_size_bytes=775_000, mime_type="application/pdf", filename="a1.pdf")
    assert gate2.should_run_vision is False

    with patch("app.services.local_ocr.run_local_tesseract_ocr") as local_mock:
        with patch("app.services.text_extraction.vision_ocr_and_extract") as vision_mock:
            skipped = run_scan_ocr_fallback(
                b"%PDF",
                "a1.pdf",
                text_original=good,
                file_size_bytes=775_000,
                mime_type="application/pdf",
            )
    assert skipped.skipped is True
    local_mock.assert_not_called()
    vision_mock.assert_not_called()

    print("smoke_ocr_usable_text_gate: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
