"""Split a multi-page PDF into single-page PDFs (isolated utility).

Used by the timesheet ingest path to turn a multi-page timesheet bundle (one
page per subcontractor) into per-page child attachments. Pure byte-in/byte-out;
no DB, no side effects.
"""
from __future__ import annotations

from io import BytesIO


def pdf_page_count(payload: bytes) -> int:
    try:
        from pypdf import PdfReader

        return len(PdfReader(BytesIO(payload)).pages)
    except Exception:  # noqa: BLE001
        return 0


def split_pdf_to_single_pages(payload: bytes, *, max_pages: int = 60) -> list[bytes]:
    """Return one single-page PDF (bytes) per source page.

    Returns an empty list if the PDF cannot be read or has <= 1 page (caller
    keeps the original attachment unchanged in that case).
    """
    try:
        from pypdf import PdfReader, PdfWriter
    except Exception:  # noqa: BLE001
        return []

    try:
        reader = PdfReader(BytesIO(payload))
    except Exception:  # noqa: BLE001
        return []

    total = len(reader.pages)
    if total <= 1:
        return []

    out: list[bytes] = []
    for idx in range(min(total, max_pages)):
        try:
            writer = PdfWriter()
            writer.add_page(reader.pages[idx])
            buf = BytesIO()
            writer.write(buf)
            out.append(buf.getvalue())
        except Exception:  # noqa: BLE001
            continue
    return out


__all__ = ["pdf_page_count", "split_pdf_to_single_pages"]
