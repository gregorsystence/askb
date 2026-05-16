"""Ingestion source adapters (SharePoint now, others later)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.core.config import get_settings
from app.services.sharepoint import SharePointClient


settings = get_settings()


@dataclass
class IngestionRoot:
    item_id: str
    drive_id: str
    source_label: str


@dataclass
class IngestionFolder:
    item_id: str
    drive_id: str
    name: str


@dataclass
class IngestionFile:
    item_id: str
    drive_id: str
    name: str
    web_url: str | None
    size: int | None


class IngestionSource(Protocol):
    def resolve_root(self, source_ref: str) -> IngestionRoot: ...

    def list_top_level_folders(self, root: IngestionRoot) -> list[IngestionFolder]: ...

    def list_files_recursive(self, folder: IngestionFolder) -> list[IngestionFile]: ...

    def download_file(self, drive_id: str, item_id: str) -> bytes: ...

    def get_file_info(self, drive_id: str, item_id: str) -> IngestionFile: ...

    def rename_file(self, drive_id: str, item_id: str, new_name: str) -> None: ...


class SharePointIngestionSource:
    """Adapter over SharePointClient, preserving current behavior."""

    def __init__(self) -> None:
        self._client = SharePointClient()

    def resolve_root(self, source_ref: str) -> IngestionRoot:
        root = self._client.resolve_shared_folder(source_ref)
        if not root.drive_id:
            raise ValueError("Could not resolve drive id from shared folder")
        return IngestionRoot(
            item_id=root.id,
            drive_id=root.drive_id,
            source_label=source_ref,
        )

    def list_top_level_folders(self, root: IngestionRoot) -> list[IngestionFolder]:
        out: list[IngestionFolder] = []
        for c in self._client.list_children_by_item(root.drive_id, root.item_id):
            if not c.is_folder:
                continue
            out.append(IngestionFolder(item_id=c.id, drive_id=root.drive_id, name=c.name))
        return out

    def list_files_recursive(self, folder: IngestionFolder) -> list[IngestionFile]:
        return [
            IngestionFile(
                item_id=f.id,
                drive_id=folder.drive_id,
                name=f.name,
                web_url=f.web_url,
                size=f.size,
            )
            for f in self._client.list_files_recursive(folder.drive_id, folder.item_id)
        ]

    def download_file(self, drive_id: str, item_id: str) -> bytes:
        return self._client.download_file(drive_id, item_id)

    def get_file_info(self, drive_id: str, item_id: str) -> IngestionFile:
        item = self._client.get_item(drive_id, item_id)
        return IngestionFile(
            item_id=item.id,
            drive_id=drive_id,
            name=item.name,
            web_url=item.web_url,
            size=item.size,
        )

    def rename_file(self, drive_id: str, item_id: str, new_name: str) -> None:
        self._client.rename_item(drive_id, item_id, new_name)


def get_ingestion_source() -> IngestionSource:
    """Factory for current ingestion mode.

    Non-SharePoint modes are intentionally not implemented yet, but this keeps
    the import pipeline swappable for upcoming Email/Folder intake paths.
    """
    mode = (settings.ingestion_source_mode or "sharepoint").strip().lower()
    if mode == "sharepoint":
        return SharePointIngestionSource()
    if mode in {"email", "folder", "hybrid"}:
        raise NotImplementedError(
            f"Ingestion source mode '{mode}' is configured but not implemented yet.",
        )
    raise ValueError(f"Unknown ingestion_source_mode: {mode}")
