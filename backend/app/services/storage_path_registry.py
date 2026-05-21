"""Storage path registry lookup."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.storage_path import StoragePath


settings = get_settings()


@dataclass
class StoragePathConfig:
    logical_name: str
    document_type_code: str | None
    sharepoint_url: str | None
    local_path: str
    bucket: str | None


def _resolve_template(template: str, *, bucket: str | None = None) -> str:
    root = Path(settings.documents_storage_root)
    parent = root.parent
    out = (
        template.replace("{datastore}", str(parent))
        .replace("{datastore_parent}", str(parent))
        .replace("{contractors_root}", str(root))
    )
    if bucket:
        out = out.replace("{bucket}", bucket)
    return out


def get_storage_path(
    db: Session,
    *,
    document_type_code: str,
    bucket: str | None = None,
) -> StoragePathConfig | None:
    stmt = select(StoragePath).where(
        StoragePath.is_active.is_(True),
        StoragePath.document_type_code == document_type_code,
    )
    if bucket:
        stmt = stmt.where((StoragePath.bucket == bucket) | (StoragePath.bucket.is_(None)))
    row = db.execute(stmt.order_by(StoragePath.bucket.desc().nullslast())).scalars().first()
    if row is None:
        return None
    return StoragePathConfig(
        logical_name=row.logical_name,
        document_type_code=row.document_type_code,
        sharepoint_url=row.sharepoint_url,
        local_path=_resolve_template(row.local_path_template, bucket=bucket or row.bucket),
        bucket=bucket or row.bucket,
    )


def record_file_storage(
    db: Session,
    *,
    original_name: str | None,
    local_path: str,
    document_type_code: str | None,
    entity_kind: str | None,
    entity_id,
    storage_path_id=None,
) -> None:
    from app.models.file_storage import FileStorage

    db.add(
        FileStorage(
            original_name=original_name,
            storage_kind="local",
            local_path=local_path,
            document_type_code=document_type_code,
            entity_kind=entity_kind,
            entity_id=entity_id,
            storage_path_id=storage_path_id,
        )
    )


__all__ = ["StoragePathConfig", "get_storage_path", "record_file_storage"]
