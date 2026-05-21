"""Contractor portrait storage helpers."""
from __future__ import annotations

import re
from pathlib import Path

from app.core.config import get_settings

_FILENAME_TOKEN_RE = re.compile(r"[^a-z0-9]+")


def safe_contractor_folder_name(contractor_name: str | None, contractor_first_name: str | None) -> str:
    raw = f"{contractor_first_name or ''} {contractor_name or ''}".strip().lower()
    safe = _FILENAME_TOKEN_RE.sub("_", raw).strip("_")
    safe = re.sub(r"_+", "_", safe)
    return safe or "unknown_contractor"


def portrait_path_for_contractor(contractor_name: str | None, contractor_first_name: str | None) -> Path:
    settings = get_settings()
    folder = safe_contractor_folder_name(contractor_name, contractor_first_name)
    return Path(settings.documents_storage_root) / folder / "user_portrait.jpg"


__all__ = ["portrait_path_for_contractor", "safe_contractor_folder_name"]
