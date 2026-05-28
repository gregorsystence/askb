#!/usr/bin/env python3
"""Smoke: unusable stub/hash cache must not skip OCR on scanned PDFs."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.ocr_fallback import (
    pdf_textlayer_looks_garbled,
    run_scan_ocr_fallback,
    should_run_vision,
    text_is_usable,
)


KSEF_GARBAGE_SAMPLE = (
    "/0 /1 □ /3 /4 /5\n"
    "/6 /7 /8 □ /9 /10 /9 /11 /12 /13 /7 /14 /10 □ /0 /1 □ /16 /17 /18\n"
    "/19 /20 /21 /22 /23 /24 /25 □ /26 /25 /27 /28 /29 /30 □ /29 /31 /0 /21 /32 /28 /33 /20 □ /16 /19 /26 /29 /0 /18\n"
) * 20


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

    assert pdf_textlayer_looks_garbled(KSEF_GARBAGE_SAMPLE)
    assert not text_is_usable(
        KSEF_GARBAGE_SAMPLE,
        file_size_bytes=705_648,
        mime_type="application/pdf",
        filename="e-FAKTURA KSeF 2026_04_01.pdf",
    )
    gate_garbage = should_run_vision(
        text_original=KSEF_GARBAGE_SAMPLE,
        file_size_bytes=705_648,
        mime_type="application/pdf",
        filename="e-FAKTURA KSeF 2026_04_01.pdf",
    )
    assert gate_garbage.should_run_vision is True
    assert gate_garbage.reason_code == "text_garbage_vision_fallback"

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
