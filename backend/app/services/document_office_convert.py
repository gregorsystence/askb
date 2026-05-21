"""LibreOffice headless conversion for Office documents (DOCX/DOC → PDF)."""
from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

_OFFICE_MIME_TYPES = {
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
_OFFICE_EXTENSIONS = {".doc", ".docx"}


def is_office_document(*, mime_type: str | None, filename: str | None) -> bool:
    mime = str(mime_type or "").strip().lower()
    if mime in _OFFICE_MIME_TYPES:
        return True
    suffix = Path(str(filename or "")).suffix.lower()
    return suffix in _OFFICE_EXTENSIONS


def convert_office_to_pdf(source_path: Path) -> Path:
    """Convert an Office document to PDF via ``soffice --headless``.

    Returns the path to the generated PDF in a temporary directory owned by the caller.
    Raises ``RuntimeError`` when conversion fails.
    """
    source = Path(source_path)
    if not source.exists():
        raise RuntimeError(f"office_convert_source_missing:{source}")

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise RuntimeError("office_convert_soffice_missing")

    out_dir = Path(tempfile.mkdtemp(prefix="askb-office-pdf-"))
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
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("office_convert_timeout") from exc

    if proc.returncode != 0:
        stderr = (proc.stderr or proc.stdout or "").strip()[:500]
        logger.error("office_convert_failed rc=%s stderr=%s", proc.returncode, stderr)
        raise RuntimeError(f"office_convert_failed:{proc.returncode}")

    expected = out_dir / f"{source.stem}.pdf"
    if not expected.exists():
        pdfs = sorted(out_dir.glob("*.pdf"))
        if not pdfs:
            raise RuntimeError("office_convert_no_pdf_output")
        expected = pdfs[0]
    return expected


__all__ = ["convert_office_to_pdf", "is_office_document"]
