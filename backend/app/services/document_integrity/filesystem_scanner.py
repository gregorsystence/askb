"""Filesystem walk + hash for integrity scans."""
from __future__ import annotations

from pathlib import Path

from app.services.invoice_file_storage import file_hash, storage_roots

_SCAN_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}


def iter_scan_roots(db) -> list[tuple[str, Path]]:
    roots = storage_roots(db)
    out: list[tuple[str, Path]] = []
    for key in ("rechnungseingang", "committed_documents"):
        root = roots.get(key)
        if root and root.exists():
            out.append((key, root))
    return out


def iter_scan_files(db) -> list[tuple[str, Path]]:
    files: list[tuple[str, Path]] = []
    for root_key, root in iter_scan_roots(db):
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if path.suffix.lower() not in _SCAN_SUFFIXES:
                continue
            files.append((root_key, path))
    return files


def hash_file_if_needed(path: Path, *, cached_hash: str | None, cached_mtime: int | None, cached_size: int | None) -> tuple[str, bool]:
    try:
        stat = path.stat()
    except OSError:
        return "", False
    if (
        cached_hash
        and cached_mtime == stat.st_mtime_ns
        and cached_size == stat.st_size
    ):
        return cached_hash, False
    try:
        return file_hash(path), True
    except OSError:
        return "", False
