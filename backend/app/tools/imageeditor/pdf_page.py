"""PDF first-page rendering helpers."""
from __future__ import annotations

from io import BytesIO

from pdf2image import convert_from_bytes


def pdf_first_page_to_jpeg_bytes(pdf_bytes: bytes, *, dpi: int = 180) -> bytes:
    images = convert_from_bytes(pdf_bytes, dpi=dpi, first_page=1, last_page=1)
    if not images:
        raise RuntimeError("PDF first page could not be rendered")
    buf = BytesIO()
    images[0].convert("RGB").save(buf, format="JPEG", quality=90)
    return buf.getvalue()


__all__ = ["pdf_first_page_to_jpeg_bytes"]
