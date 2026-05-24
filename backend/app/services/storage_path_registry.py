"""Storage path registry lookup — delegates to document_storage_paths."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app.services.document_storage_path_registry import (
    get_document_storage_path_config,
    get_sharepoint_url,
    resolve_path_template,
    resolve_storage_directory,
)


@dataclass
class StoragePathConfig:
    logical_name: str
    document_type_code: str | None
    sharepoint_url: str | None
    local_path: str
    bucket: str | None


def _ort_for_document_type(document_type_code: str, bucket: str | None = None) -> str | None:
    code = str(document_type_code or "").strip().lower()
    b = str(bucket or "").strip().lower()
    mapping = {
        "supplier_invoice": "rechnungseingang_lieferant",
        "subcontractor_invoice": "rechnungseingang_subunternehmer",
        "purchase_order": f"bestellungen_{b or 'kunde'}",
        "bank_statement": "kontoauszuege_mandant",
        "contract": "vertraege_kunde",
        "order_attachment": "bestellungen_anhaenge",
        "contract_attachment": "vertraege_anhaenge",
        "construction_plan": "baustellenplaene_kunde",
        "customer_timesheet": "stundenzettel_kunde",
        "subcontractor_timesheet": "stundenzettel_subunternehmer",
    }
    if code == "purchase_order" and b:
        return f"bestellungen_{b}"
    return mapping.get(code)


def get_storage_path(
    db: Session,
    *,
    document_type_code: str,
    bucket: str | None = None,
) -> StoragePathConfig | None:
    ort = _ort_for_document_type(document_type_code, bucket=bucket)
    cfg = get_document_storage_path_config(db, ort=ort) if ort else None
    if cfg is None:
        cfg = get_document_storage_path_config(db, document_type=document_type_code)
    if cfg is None:
        return None
    local_path = resolve_path_template(cfg.local_path_template, bucket=bucket or "")
    if local_path and not local_path.endswith("/"):
        local_path = f"{local_path}/"
    return StoragePathConfig(
        logical_name=cfg.ort,
        document_type_code=cfg.document_type,
        sharepoint_url=cfg.sharepoint_url or get_sharepoint_url(db, ort=cfg.ort),
        local_path=local_path,
        bucket=bucket,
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


def ensure_storage_directory(
    db: Session | None,
    *,
    ort: str,
    bucket: str | None = None,
    **variables: str,
) -> Path:
    return resolve_storage_directory(db, ort=ort, create=True, bucket=bucket or "", **variables)


__all__ = [
    "StoragePathConfig",
    "ensure_storage_directory",
    "get_storage_path",
    "record_file_storage",
]
