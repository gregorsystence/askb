"""OSD-based page rotation correction for OCR (isolated utility).

Some scanned timesheets (Tisoware Monatsuebersicht, IFT Arbeitszeitnachweis)
are stored rotated 270 degrees, which garbles Tesseract output. This helper
detects the dominant text orientation and returns an upright image. Upright
pages are returned unchanged, so wiring it into the Tesseract loop is safe for
all other document types.
"""
from __future__ import annotations

from typing import Any


def auto_rotate_image(img: Any) -> Any:
    """Return an orientation-corrected copy of a PIL image (best effort).

    Uses Tesseract OSD when available; falls back to the original image on any
    failure or when no confident rotation is detected.
    """
    try:
        import pytesseract
    except Exception:  # noqa: BLE001
        return img

    try:
        osd = pytesseract.image_to_osd(img, output_type=pytesseract.Output.DICT)
    except Exception:  # noqa: BLE001
        return img

    try:
        rotate = int(osd.get("rotate", 0) or 0)
        confidence = float(osd.get("orientation_conf", 0.0) or 0.0)
    except (TypeError, ValueError):
        return img

    if rotate in (90, 180, 270) and confidence >= 1.0:
        try:
            # OSD 'rotate' is the clockwise angle needed to make the page upright.
            return img.rotate(-rotate, expand=True)
        except Exception:  # noqa: BLE001
            return img
    return img


__all__ = ["auto_rotate_image"]
