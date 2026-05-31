#!/usr/bin/env python3
"""Shared text extraction + on-disk cache for the contract corpus.

Image-only signed PDFs need multi-page OCR (~slow), so the extracted text is
cached under ``backend/scripts/.cache/contract_corpus.json`` keyed by filename
and mtime. Used by the contract acceptance / parity smoke scripts.
"""
from __future__ import annotations

import json
import re
import zipfile
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
CORPUS = REPO_ROOT / "datastore" / "vorlagen" / "vertrag"
CACHE = ROOT / "scripts" / ".cache" / "contract_corpus.json"


def _docx_text(payload: bytes) -> str:
    try:
        with zipfile.ZipFile(BytesIO(payload)) as zf:
            xml = zf.read("word/document.xml").decode("utf-8", errors="ignore")
    except Exception:
        return ""
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<[^>]+>", " ", xml)
    return re.sub(r"[ \t]+", " ", xml).strip()


def _extract_text(path: Path) -> str:
    from app.services.text_extraction import extract_text_from_pdf_bytes

    payload = path.read_bytes()
    if path.suffix.lower() == ".docx":
        return _docx_text(payload)
    text = extract_text_from_pdf_bytes(payload)
    if text and len(text) > 60:
        return text
    try:
        from app.services.local_ocr import run_local_tesseract_ocr

        res = run_local_tesseract_ocr(payload, path.name, max_pages=4, dpi=180)
        return (res.text or "") if not getattr(res, "error", None) else (text or "")
    except Exception:
        return text or ""


def load_corpus_text(*, refresh: bool = False) -> dict[str, str]:
    files = sorted(p for p in CORPUS.iterdir() if p.suffix.lower() in {".pdf", ".docx"})
    cache: dict[str, dict] = {}
    if CACHE.exists() and not refresh:
        try:
            cache = json.loads(CACHE.read_text())
        except Exception:
            cache = {}
    out: dict[str, str] = {}
    dirty = False
    for path in files:
        mtime = int(path.stat().st_mtime)
        entry = cache.get(path.name)
        if entry and int(entry.get("mtime", -1)) == mtime and not refresh:
            out[path.name] = entry.get("text", "")
            continue
        text = _extract_text(path)
        out[path.name] = text
        cache[path.name] = {"mtime": mtime, "text": text}
        dirty = True
    if dirty:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(cache, ensure_ascii=False))
    return out


if __name__ == "__main__":
    data = load_corpus_text()
    for name, text in data.items():
        print(f"{name}: len={len(text)}")
