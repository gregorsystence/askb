"""Local Tesseract OCR for scanned PDFs/images (no API quota)."""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO

from app.services.text_extraction import document_bytes_to_vision_pages


@dataclass(slots=True)
class LocalOcrResult:
    text: str = ""
    page_count: int = 0
    error: str | None = None
    engine: str = "tesseract"


def run_local_tesseract_ocr(
    payload: bytes,
    filename: str,
    *,
    max_pages: int = 6,
    dpi: int = 180,
) -> LocalOcrResult:
    """OCR rasterized document pages with Tesseract."""
    pages = document_bytes_to_vision_pages(payload, dpi=dpi, max_pages=max_pages)
    if not pages:
        return LocalOcrResult(error="no_pages", engine="tesseract")

    try:
        import pytesseract
        from PIL import Image

        from app.core.config import get_settings

        settings = get_settings()
        if settings.tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd
        lang = str(settings.local_ocr_langs or "deu+pol+eng").strip() or "deu+pol+eng"
        from app.services.ocr_rotation import auto_rotate_image

        chunks: list[str] = []
        for png in pages:
            img = Image.open(BytesIO(png))
            img = auto_rotate_image(img)
            chunks.append(pytesseract.image_to_string(img, lang=lang) or "")
        text = "\n".join(part.strip() for part in chunks if part and part.strip()).strip()
        return LocalOcrResult(text=text[:20000], page_count=len(pages), engine="tesseract")
    except ImportError:
        return LocalOcrResult(error="pytesseract_not_installed", page_count=len(pages), engine="tesseract")
    except Exception as exc:  # noqa: BLE001
        err = str(exc)
        low = err.lower()
        if "tesseract" in low and ("not found" in low or "no such file" in low):
            return LocalOcrResult(error="tesseract_not_installed", page_count=len(pages), engine="tesseract")
        return LocalOcrResult(error=err[:200], page_count=len(pages), engine="tesseract")


__all__ = ["LocalOcrResult", "run_local_tesseract_ocr"]
