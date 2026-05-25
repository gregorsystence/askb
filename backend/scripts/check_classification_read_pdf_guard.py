"""Guard: scan OCR must go through ocr_fallback.run_scan_ocr_fallback or classification_read_pdf."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path


FORBIDDEN_CALL = re.compile(r"\bvision_ocr_and_extract\s*\(")
ALLOWED_FILES = (
    "backend/app/services/classification_read_pdf.py",
    "backend/app/services/ocr_fallback.py",
    "backend/app/services/text_extraction.py",
)
SCAN_FILES = (
    "backend/app/services/email_stage.py",
    "backend/app/services/document_import.py",
)


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    violations: list[str] = []
    for rel in SCAN_FILES:
        path = root / rel
        try:
            content = path.read_text(encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            violations.append(f"{rel}:unreadable:{exc}")
            continue
        if FORBIDDEN_CALL.search(content):
            violations.append(f"{rel}:direct_vision_ocr_and_extract")

    read_pdf = root / "backend/app/services/classification_read_pdf.py"
    if not read_pdf.is_file():
        violations.append("classification_read_pdf.py:missing")
    else:
        content = read_pdf.read_text(encoding="utf-8")
        if "read_pdf_for_classification" not in content:
            violations.append("classification_read_pdf.py:missing_read_pdf_for_classification")
        if "run_scan_ocr_fallback" not in content:
            violations.append("classification_read_pdf.py:missing_run_scan_ocr_fallback")

    ocr_fb = root / "backend/app/services/ocr_fallback.py"
    if not ocr_fb.is_file() or "run_scan_ocr_fallback" not in ocr_fb.read_text(encoding="utf-8"):
        violations.append("ocr_fallback.py:missing_run_scan_ocr_fallback")

    print(json.dumps({"violations": violations}, ensure_ascii=False))
    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
