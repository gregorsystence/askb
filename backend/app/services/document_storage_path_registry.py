"""Lookup and path resolution for document_storage_paths (single SoT for storage locations)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.document_storage_path import DocumentStoragePath

settings = get_settings()

# (ort, document_type, local_path_template, sharepoint_url)
DOCUMENT_STORAGE_PATH_SEEDS: tuple[tuple[str, str | None, str, str | None], ...] = (
    ("raw_email", None, "{datastore}/raw/email/", None),
    ("contractors_root", None, "{contractors_root}/", None),
    ("rechnungseingang_root", None, "{datastore}/rechnungseingang/", None),
    ("committed_documents_base", None, "{datastore}/committed/documents/", None),
    (
        "committed_documents",
        None,
        "{datastore}/committed/documents/{owner_kind}/{owner_ref}/{doc_type}/{year}/",
        None,
    ),
    (
        "rechnungseingang_lieferant",
        "supplier_invoice",
        "{datastore}/rechnungseingang/lieferant/",
        settings.sharepoint_invoice_archive_url or settings.sharepoint_import_default_url,
    ),
    (
        "rechnungseingang_subunternehmer",
        "subcontractor_invoice",
        "{datastore}/rechnungseingang/subunternehmer/",
        settings.sharepoint_invoice_archive_url or settings.sharepoint_import_default_url,
    ),
    (
        "rechnungseingang_wrong",
        "subcontractor_invoice",
        "{datastore}/rechnungseingang/wrong/",
        settings.sharepoint_invoice_archive_url or settings.sharepoint_import_default_url,
    ),
    (
        "bestellungen_kunde",
        "purchase_order",
        "{datastore}/bestellungen/kunde/",
        settings.sharepoint_order_customer_url,
    ),
    (
        "bestellungen_subunternehmer",
        "purchase_order",
        "{datastore}/bestellungen/subunternehmer/",
        settings.sharepoint_order_subcontractor_url or settings.sharepoint_import_default_url,
    ),
    (
        "kontoauszuege_mandant",
        "bank_statement",
        "{datastore}/kontoauszuege/mandant/",
        settings.sharepoint_bank_statement_url,
    ),
    ("vertraege_kunde", "contract", "{datastore}/vertraege/kunde/", None),
    (
        "contracts_customers",
        "contract",
        "{datastore}/contracts/customers/",
        settings.sharepoint_contract_customer_url or settings.sharepoint_import_default_url,
    ),
    (
        "contracts_contractors",
        "contract",
        "{datastore}/contracts/contractors/",
        settings.sharepoint_contract_subcontractor_url or settings.sharepoint_import_default_url,
    ),
    (
        "bestellungen_anhaenge",
        "order_attachment",
        "{datastore}/bestellungen/{bucket}/anhaenge/",
        None,
    ),
    (
        "vertraege_anhaenge",
        "contract_attachment",
        "{datastore}/vertraege/kunde/anhaenge/",
        None,
    ),
    (
        "baustellenplaene_kunde",
        "construction_plan",
        "{datastore}/baustellenplaene/kunde/",
        None,
    ),
    (
        "stundenzettel_kunde",
        "customer_timesheet",
        "{datastore}/stundenzettel/kunde/",
        None,
    ),
    (
        "stundenzettel_subunternehmer",
        "subcontractor_timesheet",
        "{datastore}/stundenzettel/subunternehmer/",
        None,
    ),
    (
        # Andere Dokumente: local layout groups by category path + year. The
        # SharePoint root is the dedicated "Andere Dokumente" share; category
        # subfolders are created on demand. DB row (/einstellungen/pfade) overrides.
        "anderedokumente",
        "other",
        "{datastore}/anderedokumente/{category_path}/{year}/",
        "https://anlagenservicekaibischoff.sharepoint.com/:f:/s/AnlagenserviceKaiBischoff2/IgDqhdXWx9mxRa87xjLJR6zbAf2GBmSE0dM2__xWkeUncoY?e=lhYEIK",
    ),
    (
        "sharepoint_import_default",
        None,
        "",
        settings.sharepoint_import_default_url,
    ),
    (
        "sharepoint_invoice_archive",
        None,
        "",
        settings.sharepoint_invoice_archive_url or settings.sharepoint_import_default_url,
    ),
    (
        "sharepoint_order_customer",
        None,
        "",
        settings.sharepoint_order_customer_url,
    ),
    (
        "sharepoint_order_subcontractor",
        None,
        "",
        settings.sharepoint_order_subcontractor_url or settings.sharepoint_import_default_url,
    ),
    (
        "sharepoint_bank_statement",
        None,
        "",
        settings.sharepoint_bank_statement_url,
    ),
    (
        "sharepoint_contract_customer",
        None,
        "",
        settings.sharepoint_contract_customer_url or settings.sharepoint_import_default_url,
    ),
    (
        "sharepoint_contract_subcontractor",
        None,
        "",
        settings.sharepoint_contract_subcontractor_url or settings.sharepoint_import_default_url,
    ),
)

_DEFAULT_BY_ORT: dict[str, DocumentStoragePath] = {}


def _materialize_defaults() -> None:
    if _DEFAULT_BY_ORT:
        return
    for ort, document_type, local_path, sharepoint_url in DOCUMENT_STORAGE_PATH_SEEDS:
        row = DocumentStoragePath(
            ort=ort,
            document_type=document_type,
            local_path=local_path,
            sharepoint_url=sharepoint_url,
        )
        _DEFAULT_BY_ORT[ort] = row


def _load_row(db: Session | None, *, ort: str | None = None, document_type: str | None = None) -> DocumentStoragePath | None:
    if db is not None:
        stmt = select(DocumentStoragePath)
        if ort:
            stmt = stmt.where(DocumentStoragePath.ort == ort)
        elif document_type:
            stmt = stmt.where(DocumentStoragePath.document_type == document_type)
        else:
            return None
        found = db.execute(stmt.limit(1)).scalar_one_or_none()
        if found is not None:
            return found
    _materialize_defaults()
    if ort:
        return _DEFAULT_BY_ORT.get(ort)
    if document_type:
        for row in _DEFAULT_BY_ORT.values():
            if row.document_type == document_type:
                return row
    return None


@dataclass
class DocumentStoragePathConfig:
    ort: str
    document_type: str | None
    local_path_template: str
    sharepoint_url: str | None


def get_document_storage_path_config(
    db: Session | None,
    *,
    ort: str | None = None,
    document_type: str | None = None,
) -> DocumentStoragePathConfig | None:
    row = _load_row(db, ort=ort, document_type=document_type)
    if row is None:
        return None
    return DocumentStoragePathConfig(
        ort=row.ort,
        document_type=row.document_type,
        local_path_template=row.local_path,
        sharepoint_url=row.sharepoint_url,
    )


def resolve_path_template(template: str, **variables: str) -> str:
    root = Path(settings.documents_storage_root).parent
    contractors = Path(settings.documents_storage_root)
    out = (
        str(template or "")
        .replace("{datastore}", str(root))
        .replace("{datastore_parent}", str(root))
        .replace("{contractors_root}", str(contractors))
    )
    for key, value in variables.items():
        out = out.replace("{" + key + "}", str(value or ""))
    return out


def resolve_storage_directory(
    db: Session | None,
    *,
    ort: str,
    create: bool = True,
    **variables: str,
) -> Path:
    cfg = get_document_storage_path_config(db, ort=ort)
    if cfg is None or not str(cfg.local_path_template or "").strip():
        raise ValueError(f"unknown storage ort: {ort}")
    path = Path(resolve_path_template(cfg.local_path_template, **variables))
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def get_sharepoint_url(db: Session | None, *, ort: str) -> str | None:
    cfg = get_document_storage_path_config(db, ort=ort)
    if cfg is None:
        return None
    url = str(cfg.sharepoint_url or "").strip()
    return url or None


def ort_for_category_bucket(category: str, bucket: str | None = None) -> str:
    cat = str(category or "").strip().lower()
    b = str(bucket or "").strip().lower()
    if cat == "bestellungen":
        return f"bestellungen_{b or 'kunde'}"
    if cat == "kontoauszuege":
        return "kontoauszuege_mandant"
    if cat == "vertraege":
        return "vertraege_kunde"
    if cat == "contracts":
        return f"contracts_{b or 'customers'}"
    if cat == "stundenzettel":
        return f"stundenzettel_{b or 'subunternehmer'}"
    if cat == "baustellenplaene":
        return "baustellenplaene_kunde"
    if b:
        return f"{cat}_{b}"
    return cat


__all__ = [
    "DOCUMENT_STORAGE_PATH_SEEDS",
    "DocumentStoragePathConfig",
    "get_document_storage_path_config",
    "get_sharepoint_url",
    "ort_for_category_bucket",
    "resolve_path_template",
    "resolve_storage_directory",
]
