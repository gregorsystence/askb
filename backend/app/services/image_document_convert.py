"""Raster image → PDF conversion (LibreOffice headless), reusable across mail-stage OCR."""
from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

_IMAGE_MIME_TYPES = {
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/gif",
    "image/webp",
    "image/tiff",
    "image/bmp",
}
_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".tif", ".tiff", ".bmp"}


def is_raster_image_document(*, mime_type: str | None, filename: str | None) -> bool:
    mime = str(mime_type or "").strip().lower()
    if mime in _IMAGE_MIME_TYPES or mime.startswith("image/"):
        return True
    suffix = Path(str(filename or "")).suffix.lower()
    return suffix in _IMAGE_EXTENSIONS


def _convert_image_to_pdf_pillow(source: Path, out_dir: Path) -> Path:
    try:
        from PIL import Image  # type: ignore
    except Exception as exc:
        raise RuntimeError("image_convert_pillow_missing") from exc
    target = out_dir / f"{source.stem}.pdf"
    img = Image.open(source)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    img.save(target, format="PDF", resolution=150.0)
    if not target.exists() or target.stat().st_size <= 0:
        raise RuntimeError("image_convert_pillow_no_output")
    return target


def convert_image_to_pdf(source_path: Path) -> Path:
    """Convert a raster image to PDF (LibreOffice first, Pillow fallback).

    Returns the path to the generated PDF in a temporary directory owned by the caller.
    """
    source = Path(source_path)
    if not source.exists():
        raise RuntimeError(f"image_convert_source_missing:{source}")
    if not is_raster_image_document(mime_type=None, filename=source.name):
        raise RuntimeError(f"image_convert_unsupported_type:{source.suffix}")

    out_dir = Path(tempfile.mkdtemp(prefix="askb-image-pdf-"))
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        cmd = [
            soffice,
            "--headless",
            "--norestore",
            "--nolockcheck",
            "--nodefault",
            "--nofirststartwizard",
            "--convert-to",
            "pdf",
            "--outdir",
            str(out_dir),
            str(source),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
        except subprocess.TimeoutExpired:
            logger.warning("image_convert_soffice_timeout source=%s", source)
        else:
            if proc.returncode == 0:
                expected = out_dir / f"{source.stem}.pdf"
                if not expected.exists():
                    pdfs = sorted(out_dir.glob("*.pdf"))
                    expected = pdfs[0] if pdfs else expected
                if expected.exists() and expected.stat().st_size > 0:
                    return expected
            stderr = (proc.stderr or proc.stdout or "").strip()[:300]
            logger.warning("image_convert_soffice_failed source=%s stderr=%s", source, stderr)

    try:
        return _convert_image_to_pdf_pillow(source, out_dir)
    except Exception as exc:
        logger.error("image_convert_pillow_failed source=%s err=%s", source, exc)
        raise RuntimeError(f"image_convert_failed:{type(exc).__name__}") from exc


__all__ = ["convert_image_to_pdf", "is_raster_image_document"]
