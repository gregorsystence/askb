"""Persist raster images as preview PDFs beside the original file."""
from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Any

from app.services.convert_and_save_doc import preview_pdf_path_for_source
from app.services.image_document_convert import convert_image_to_pdf, is_raster_image_document

logger = logging.getLogger(__name__)


def _preview_is_fresh(*, source_path: Path, preview_path: Path) -> bool:
    if not preview_path.exists() or not source_path.exists():
        return False
    try:
        if preview_path.stat().st_size <= 0:
            return False
        return preview_path.stat().st_mtime >= source_path.stat().st_mtime
    except OSError:
        return False


def convert_and_save_image(
    source_path: Path,
    *,
    original_filename: str | None = None,
    source_mime_type: str | None = None,
) -> dict[str, Any]:
    """Convert a raster image to a persisted preview PDF next to the source file."""
    source = Path(source_path)
    out: dict[str, Any] = {
        "source_path": str(source),
        "source_file_path": str(source),
        "source_original_filename": original_filename or source.name,
        "source_mime_type": source_mime_type,
        "preview_pdf_path": None,
        "convert_status": "skipped",
        "convert_error": None,
        "reused_existing": False,
    }
    if not is_raster_image_document(mime_type=source_mime_type, filename=original_filename or source.name):
        return out
    if not source.exists():
        out["convert_status"] = "failed"
        out["convert_error"] = "source_missing"
        return out

    preview_path = preview_pdf_path_for_source(source)
    out["preview_pdf_path"] = str(preview_path)
    if _preview_is_fresh(source_path=source, preview_path=preview_path):
        out["convert_status"] = "done"
        out["reused_existing"] = True
        return out

    try:
        temp_pdf = convert_image_to_pdf(source)
        preview_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(temp_pdf, preview_path)
        out["convert_status"] = "done"
        return out
    except Exception as exc:
        logger.warning("convert_and_save_image_failed source=%s err=%s", source, exc)
        out["convert_status"] = "failed"
        out["convert_error"] = str(exc)[:240]
        return out


__all__ = ["convert_and_save_image"]
