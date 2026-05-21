#!/usr/bin/env python3
"""PoC: render first PDF page to JPEG using pdf2image."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.tools.imageeditor.pdf_page import pdf_first_page_to_jpeg_bytes


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: poc_pdf_first_page_to_jpeg.py <input.pdf> [output.jpg]", file=sys.stderr)
        return 2
    src = Path(sys.argv[1])
    dst = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/poc_page1.jpg")
    data = src.read_bytes()
    jpeg = pdf_first_page_to_jpeg_bytes(data)
    dst.write_bytes(jpeg)
    print(f"Wrote {dst} ({len(jpeg)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
