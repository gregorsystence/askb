#!/usr/bin/env python3
"""Smoke: A1 document text must not be overridden to welder by filename tokens."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.services.matchers.classify_attachment import classify_attachment_after_text
from app.services.matchers.classification_validate import validate_classification_candidate
from app.services.matchers.doc_type_buzzwords import build_classification_text_blob

POLISH_A1 = """
INFORMACJE DLA POSIADACZA
Formularz A1
Zaświadczenie o prawie właściwym w zakresie ubezpieczeń społecznych
Data rozpoczęcia 2026-04-01
""".strip()


def main() -> int:
    filename = "Schweißer und Schmelzer -Połączony PDF 20260424 13.59.28.pdf"
    blob = build_classification_text_blob(document_text=POLISH_A1, attachment_names=[filename])
    validated, reasons = validate_classification_candidate("a1", text=blob)
    if validated == "welder_pass":
        print(f"FAIL: A1 candidate overridden to welder by filename: {reasons}")
        return 1

    db = SessionLocal()
    try:
        meta = classify_attachment_after_text(
            db=db,
            subject="Zertifikate",
            sender="adrianochocki1992@gmail.com",
            body_hint="Hallo, ich sende dir die Zertifikate",
            attachment_name=filename,
            text_original=POLISH_A1,
            text_german=POLISH_A1,
        )
        hint = str(meta.get("classification_hint") or "")
        if hint == "welder_pass":
            print(f"FAIL: Polish A1 OCR classified as welder_pass reasons={meta.get('validation_reasons')}")
            return 1
        if hint != "a1":
            print(f"FAIL: expected a1 from document text, got {hint!r}")
            return 1
    finally:
        db.close()

    print("smoke_a1_not_welder_filename_override: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
