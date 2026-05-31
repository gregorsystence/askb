#!/usr/bin/env python3
"""Acceptance smoke: timesheet 3-type integration against the real corpus.

Checks:
  1. Subtype detection 100% for tisoware / ASKB(StandardA) / IFT(StandardB).
  2. xlsx "Anhang zur Rechnung" -> invoice-attachment collision (mime+folder).
  3. Multi-page split -> N single-page PDFs.
  4. Handwriting page -> needs_vision (no Tesseract lines/workers).

Run: cd backend && ./.venv/bin/python scripts/acceptance_timesheet_corpus.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.services.local_ocr import run_local_tesseract_ocr
from app.services.matchers import timesheet_subtype
from app.services.matchers.timesheet_lines_extract import collect_worker_names, extract_lines_from_text
from app.services.pdf_page_split import pdf_page_count, split_pdf_to_single_pages

CORPUS = Path("/root/askb/datastore/vorlagen/Zeitabrechnung")
ASKB = CORPUS / "Thomas  Tom Bäumel.pdf"
IFT = CORPUS / "iftdoc01455720260430083339_i.pdf"
TISO = CORPUS / "tisoware_format.pdf"
XLSX = CORPUS / "Rechnung Chemie 1210326.xlsx"


def main() -> int:
    db = SessionLocal()
    failures: list[str] = []
    try:
        # 1. subtype detection on real OCR (page 1 is enough; headers repeat)
        for path, expected in ((ASKB, "standard_a"), (TISO, "tisoware"), (IFT, "standard_b")):
            if not path.exists():
                failures.append(f"missing_corpus:{path.name}")
                continue
            ocr = run_local_tesseract_ocr(path.read_bytes(), path.name, max_pages=1)
            res = timesheet_subtype.detect_subtype(ocr.text or "", db=db)
            ok = res.subtype == expected
            print(f"[{'OK' if ok else 'FAIL'}] {path.name}: subtype={res.subtype} (expected {expected}) conf={res.confidence:.2f}")
            if not ok:
                failures.append(f"subtype:{path.name}")

        # 2. xlsx collision via mime + sent-items folder
        res = timesheet_subtype.detect_subtype(
            "",
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            source_folder="Sent Items",
            db=db,
        )
        ok = res.is_invoice_attachment_collision
        print(f"[{'OK' if ok else 'FAIL'}] xlsx in Sent Items -> collision={res.is_invoice_attachment_collision} reasons={res.collision_reasons}")
        if not ok:
            failures.append("xlsx_collision")

        # 3. multi-page split
        for path, min_pages in ((TISO, 2), (IFT, 12)):
            if not path.exists():
                continue
            data = path.read_bytes()
            count = pdf_page_count(data)
            pages = split_pdf_to_single_pages(data)
            ok = count >= min_pages and len(pages) == count
            print(f"[{'OK' if ok else 'FAIL'}] {path.name}: page_count={count} split={len(pages)} (>= {min_pages})")
            if not ok:
                failures.append(f"split:{path.name}")

        # 4. handwriting page -> needs_vision (IFT page 1 has no Tesseract data rows)
        ift_ocr = run_local_tesseract_ocr(IFT.read_bytes(), IFT.name, max_pages=1)
        lines = extract_lines_from_text(ift_ocr.text or "")
        workers = collect_worker_names(ift_ocr.text or "")
        needs_vision = (not lines) or (not workers)
        print(f"[{'OK' if needs_vision else 'FAIL'}] IFT handwriting page: lines={len(lines)} workers={len(workers)} needs_vision={needs_vision}")
        if not needs_vision:
            failures.append("ift_needs_vision")

        # ASKB printed page -> lines + workers extracted (no vision needed)
        askb_ocr = run_local_tesseract_ocr(ASKB.read_bytes(), ASKB.name, max_pages=1)
        askb_lines = extract_lines_from_text(askb_ocr.text or "")
        askb_workers = collect_worker_names(askb_ocr.text or "")
        print(f"[info] ASKB printed page: lines={len(askb_lines)} workers={askb_workers}")

        if failures:
            print(f"\nFAILURES: {failures}")
            return 1
        print("\nACCEPTANCE PASSED")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
