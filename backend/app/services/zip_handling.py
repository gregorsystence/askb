"""Safe ZIP expansion for mail-stage attachments.

Graph/file attachments that are ZIP archives are expanded at ingest time.
Only extracted document files become ``MailStageAttachment`` rows; the ZIP
container itself is not persisted.
"""
from __future__ import annotations

import io
import logging
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

logger = logging.getLogger(__name__)

MAX_ZIP_ENTRIES = 50
MAX_ZIP_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
MAX_ZIP_ENTRY_BYTES = 50 * 1024 * 1024

_ZIP_EXTENSIONS = {".zip"}
_ZIP_MIME_TYPES = {
    "application/zip",
    "application/x-zip-compressed",
    "multipart/x-zip",
}

# Document-like extensions we expect in accounting mail attachments.
_ALLOWED_ENTRY_EXTENSIONS = {
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".csv",
    ".png",
    ".jpg",
    ".jpeg",
    ".tif",
    ".tiff",
    ".txt",
    ".xml",
}

_MIME_BY_EXT = {
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".txt": "text/plain",
    ".xml": "application/xml",
}

_SKIP_PREFIXES = ("__macosx/",)
_SKIP_BASENAMES = {".ds_store", "thumbs.db", "desktop.ini"}


@dataclass(frozen=True, slots=True)
class AttachmentCandidate:
    attachment_name: str
    payload: bytes
    mime_type: str | None
    zip_source_archive: str | None = None


def is_zip_archive(*, attachment_name: str | None, mime_type: str | None, payload: bytes | None = None) -> bool:
    name_low = str(attachment_name or "").strip().lower()
    mime_low = str(mime_type or "").strip().lower()
    if mime_low in _ZIP_MIME_TYPES:
        return True
    if Path(name_low).suffix.lower() in _ZIP_EXTENSIONS:
        return True
    if payload and len(payload) >= 4 and payload[:2] == b"PK":
        return True
    return False


def _safe_entry_basename(entry_name: str) -> str | None:
    normalized = str(entry_name or "").replace("\\", "/").strip()
    if not normalized or normalized.endswith("/"):
        return None
    pure = PurePosixPath(normalized)
    if any(part in {".", ".."} for part in pure.parts):
        return None
    low_path = pure.as_posix().lower()
    if any(low_path.startswith(prefix) for prefix in _SKIP_PREFIXES):
        return None
    base = pure.name.strip()
    if not base or base.lower() in _SKIP_BASENAMES:
        return None
    safe = re.sub(r"[^a-zA-Z0-9_.-]+", "_", base).strip("._")
    return safe or None


def _guess_mime_type(filename: str) -> str | None:
    ext = Path(filename).suffix.lower()
    return _MIME_BY_EXT.get(ext)


def _entry_allowed(filename: str) -> bool:
    ext = Path(filename).suffix.lower()
    return ext in _ALLOWED_ENTRY_EXTENSIONS


def _dedupe_names(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out: list[str] = []
    for name in names:
        stem = Path(name).stem
        ext = Path(name).suffix
        count = seen.get(name, 0) + 1
        seen[name] = count
        if count == 1:
            out.append(name)
            continue
        out.append(f"{stem}_{count}{ext}")
    return out


def extract_zip_documents(*, payload: bytes, archive_name: str) -> list[AttachmentCandidate]:
    archive_label = Path(str(archive_name or "archive.zip")).name or "archive.zip"
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            infos = [info for info in zf.infolist() if not info.is_dir()]
            if not infos:
                return []

            if len(infos) > MAX_ZIP_ENTRIES:
                logger.warning("zip_extract_too_many_entries archive=%s count=%s", archive_label, len(infos))
                infos = infos[:MAX_ZIP_ENTRIES]

            total_uncompressed = 0
            extracted: list[tuple[str, bytes]] = []
            for info in infos:
                basename = _safe_entry_basename(info.filename)
                if not basename or not _entry_allowed(basename):
                    continue
                uncompressed = int(getattr(info, "file_size", 0) or 0)
                if uncompressed <= 0 or uncompressed > MAX_ZIP_ENTRY_BYTES:
                    continue
                total_uncompressed += uncompressed
                if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                    logger.warning("zip_extract_size_cap archive=%s", archive_label)
                    break
                try:
                    data = zf.read(info)
                except RuntimeError as exc:
                    logger.warning(
                        "zip_extract_read_failed archive=%s entry=%s reason=%s",
                        archive_label,
                        info.filename,
                        str(exc)[:200],
                    )
                    continue
                if not data or len(data) > MAX_ZIP_ENTRY_BYTES:
                    continue
                extracted.append((basename, data))
    except zipfile.BadZipFile:
        logger.warning("zip_extract_bad_archive archive=%s", archive_label)
        return []
    except Exception as exc:  # noqa: BLE001
        logger.warning("zip_extract_open_failed archive=%s reason=%s", archive_label, str(exc)[:200])
        return []

    if not extracted:
        return []

    names = _dedupe_names([name for name, _ in extracted])
    out: list[AttachmentCandidate] = []
    for (basename, data), final_name in zip(extracted, names, strict=True):
        out.append(
            AttachmentCandidate(
                attachment_name=final_name,
                payload=data,
                mime_type=_guess_mime_type(final_name),
                zip_source_archive=archive_label,
            )
        )
    return out


def expand_attachment_candidates(
    *,
    attachment_name: str,
    mime_type: str | None,
    payload: bytes,
) -> list[AttachmentCandidate]:
    """Return one or more attachment candidates for stage ingest."""
    if not payload:
        return []
    if not is_zip_archive(attachment_name=attachment_name, mime_type=mime_type, payload=payload):
        return [
            AttachmentCandidate(
                attachment_name=attachment_name,
                payload=payload,
                mime_type=mime_type,
            )
        ]
    extracted = extract_zip_documents(payload=payload, archive_name=attachment_name)
    if extracted:
        return extracted
    logger.warning(
        "zip_extract_no_supported_documents archive=%s bytes=%s",
        attachment_name,
        len(payload),
    )
    return []


__all__ = [
    "AttachmentCandidate",
    "expand_attachment_candidates",
    "extract_zip_documents",
    "is_zip_archive",
]
