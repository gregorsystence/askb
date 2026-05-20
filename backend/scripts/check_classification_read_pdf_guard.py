"""Guard: PDF vision OCR must only be invoked via classification_read_pdf."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path


FORBIDDEN_CALL = re.compile(r"\bvision_ocr_and_extract\s*\(")
ALLOWED_FILE = "backend/app/services/classification_read_pdf.py"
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

    allowed_path = root / ALLOWED_FILE
    if not allowed_path.is_file():
        violations.append(f"{ALLOWED_FILE}:missing")
    else:
        allowed_content = allowed_path.read_text(encoding="utf-8")
        if "read_pdf_for_classification" not in allowed_content:
            violations.append(f"{ALLOWED_FILE}:missing_read_pdf_for_classification")
        if not FORBIDDEN_CALL.search(allowed_content):
            violations.append(f"{ALLOWED_FILE}:vision_entry_missing")

    summary = {
        "scanned_files": list(SCAN_FILES),
        "allowed_module": ALLOWED_FILE,
        "violations": violations,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 2 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
