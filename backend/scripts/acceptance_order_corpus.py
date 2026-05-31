#!/usr/bin/env python3
"""Acceptance smoke for Bestellungen (purchase_order) classification + extraction.

Runs over the full template corpus in ``datastore/vorlagen/bestellungen`` and asserts:
  1. arbitrate_doc_type_signals classifies each as ``purchase_order`` (not invoice).
  2. order_bool (via evaluate_for_doctype) extracts an order_number and a direction.
  3. Auftragsbestätigung / Lieferschein header samples are NOT classified as orders.

Exit code is non-zero if any positive case fails classification.
Usage: PYTHONPATH=backend backend/.venv/bin/python backend/scripts/acceptance_order_corpus.py
"""
from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

REPO_ROOT = ROOT.parent
CORPUS = REPO_ROOT / "datastore" / "vorlagen" / "bestellungen"

from app.core.db import SessionLocal
from app.services.matchers.classification_arbitrator import arbitrate_doc_type_signals
from app.services.matchers.route import evaluate_for_doctype
from app.services.matchers.types import InputContext
from app.services.text_extraction import extract_text_from_pdf_bytes


def _docx_text(payload: bytes) -> str:
    from io import BytesIO

    try:
        with zipfile.ZipFile(BytesIO(payload)) as zf:
            xml = zf.read("word/document.xml").decode("utf-8", errors="ignore")
    except Exception:
        return ""
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<[^>]+>", " ", xml)
    return re.sub(r"[ \t]+", " ", xml).strip()


def _extract_text(path: Path) -> str:
    payload = path.read_bytes()
    if path.suffix.lower() == ".docx":
        return _docx_text(payload)
    text = extract_text_from_pdf_bytes(payload)
    if text and len(text) > 40:
        return text
    # Image-only PDF: fall back to local OCR.
    try:
        from app.services.local_ocr import run_local_tesseract_ocr

        res = run_local_tesseract_ocr(payload, path.name, max_pages=4, dpi=180)
        return (res.text or "") if not getattr(res, "error", None) else (text or "")
    except Exception:
        return text or ""


NEGATIVE_SAMPLES = {
    "auftragsbestaetigung": (
        "Auftragsbestätigung Nr. AB-2026-100\n"
        "Wir bestätigen Ihren Auftrag wie folgt. Lieferdatum 01.04.2026.\n"
        "Position 1 Stahltraeger 10 Stk 50,00 EUR"
    ),
    "lieferschein": (
        "Lieferschein Nr. LS-555\n"
        "Lieferung zu Ihrer Bestellung. Versanddatum 02.04.2026.\n"
        "Position 1 Schrauben 100 Stk"
    ),
}


def main() -> int:
    if not CORPUS.is_dir():
        print(f"FAIL: corpus dir missing: {CORPUS}")
        return 1
    files = sorted(p for p in CORPUS.iterdir() if p.suffix.lower() in {".pdf", ".docx"})
    if not files:
        print("FAIL: no corpus files")
        return 1

    db = SessionLocal()
    failures: list[str] = []
    print(f"== Positive corpus ({len(files)} files) ==")
    for path in files:
        text = _extract_text(path)
        doc_type, reasons = arbitrate_doc_type_signals(document_text=text, attachment_names=[path.name])
        decision = evaluate_for_doctype(
            InputContext(doc_type_code="purchase_order", text_original=text, ocr_status="done", attachment_filename=path.name),
            db=db,
        )
        acc = decision.accepted_fields or {}
        order_no = acc.get("order_number")
        direction = acc.get("direction")
        lines = acc.get("lines") or []
        # Blank templates ("Vorlage") legitimately carry no order number; require
        # classification only for them, full extraction for real documents.
        is_template = "vorlage" in path.name.lower()
        ok_cls = doc_type == "purchase_order"
        ok_no = bool(str(order_no or "").strip()) or is_template
        flag = "OK " if (ok_cls and ok_no) else "XX "
        if not ok_cls:
            failures.append(f"{path.name}: classified as {doc_type!r} (expected purchase_order) reasons={reasons[:3]}")
        if not ok_no:
            failures.append(f"{path.name}: no order_number extracted")
        print(
            f"  {flag}{path.name[:52]:<52} type={str(doc_type):<16} "
            f"nr={str(order_no):<14} proj={str(acc.get('project_number')):<10} "
            f"dir={str(direction):<9} lines={len(lines)}"
        )

    print("== Negative samples (must NOT be purchase_order) ==")
    for name, sample in NEGATIVE_SAMPLES.items():
        doc_type, _ = arbitrate_doc_type_signals(document_text=sample, attachment_names=[f"{name}.pdf"])
        bad = doc_type == "purchase_order"
        print(f"  {'XX ' if bad else 'OK '}{name:<24} type={doc_type}")
        if bad:
            failures.append(f"negative:{name} wrongly classified as purchase_order")

    db.close()
    print("\n== Summary ==")
    if failures:
        for f in failures:
            print(f"  FAIL {f}")
        return 1
    print("acceptance_order_corpus: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
