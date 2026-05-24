"""SharePoint contractor folder ensure + scheine upload (vorname nachname convention)."""
from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from sqlalchemy import or_, select

from app.models._base import OwnerKind
from app.models.contractor import Contractor
from app.models.document import Document, DocumentType
from app.services.document_import import _build_target_filename
from app.services.document_storage_path_registry import get_sharepoint_url
from app.services.sharepoint import SharePointClient, SharePointError

logger = logging.getLogger(__name__)
settings = get_settings()


def sharepoint_folder_name_for_contractor(contractor: Contractor) -> str:
    first = str(contractor.contractor_first_name or "").strip()
    last = str(contractor.contractor_name or "").strip()
    parts = [p for p in (first, last) if p]
    return " ".join(parts) if parts else last or first or "unbekannt"


def ensure_contractor_sharepoint_folder(contractor: Contractor) -> tuple[str, str, str]:
    """Ensure Nachunternehmer subfolder exists; returns (drive_id, folder_item_id, folder_name)."""
    client = SharePointClient()
    root_url = (
        get_sharepoint_url(None, ort="sharepoint_import_default")
        or str(settings.sharepoint_import_default_url or "").strip()
    )
    if not root_url:
        raise SharePointError("sharepoint_import_default_url missing")
    root = client.resolve_shared_folder(root_url)
    if not root.drive_id or not root.id:
        raise SharePointError("sharepoint root could not be resolved")
    folder_name = sharepoint_folder_name_for_contractor(contractor)
    folder = client.ensure_child_folder(str(root.drive_id), str(root.id), folder_name)
    return str(root.drive_id), str(folder.id), folder_name


def _parse_notes(raw: str | None) -> dict:
    try:
        notes = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return notes if isinstance(notes, dict) else {}


def upload_scheine_document_to_sharepoint(
    db: Session,
    *,
    document: Document,
    contractor: Contractor,
    document_type: DocumentType,
) -> bool:
    """Upload committed scheine PDF to contractor SharePoint folder with canonical filename."""
    if str(document.sharepoint_copy_status or "") == "done" and str(document.sharepoint_item_id or "").strip():
        return True
    path = Path(str(document.file_path or ""))
    if not path.is_file():
        document.sharepoint_copy_status = "failed"
        document.sharepoint_copy_last_error = "local_file_missing"
        document.sharepoint_copy_last_attempt_at = datetime.now(UTC)
        return False
    try:
        drive_id, folder_id, folder_name = ensure_contractor_sharepoint_folder(contractor)
    except Exception as exc:  # noqa: BLE001
        document.sharepoint_copy_status = "failed"
        document.sharepoint_copy_last_error = f"folder_ensure_failed:{exc}"[:600]
        document.sharepoint_copy_last_attempt_at = datetime.now(UTC)
        document.sharepoint_copy_attempts = int(document.sharepoint_copy_attempts or 0) + 1
        logger.warning("sharepoint folder ensure failed contractor_id=%s: %s", contractor.id, exc)
        return False

    issue = document.issue_date or document.valid_from or document.valid_until or date.today()
    target_name = _build_target_filename(
        issue,
        document_type.label_de or document_type.code or "schein",
        contractor.contractor_name,
        page_index=document.page_index,
        page_count=document.page_count,
    )
    client = SharePointClient()
    try:
        existing = client.find_child_by_name(drive_id, folder_id, target_name)
        web_url: str | None = None
        if existing is not None and not existing.is_folder:
            document.sharepoint_item_id = existing.id
            web_url = existing.web_url
        else:
            uploaded = client.upload_file_to_folder(
                drive_id=drive_id,
                parent_item_id=folder_id,
                file_name=target_name,
                content=path.read_bytes(),
            )
            document.sharepoint_item_id = uploaded.id
            web_url = uploaded.web_url
        notes = _parse_notes(document.notes)
        notes.update(
            {
                "sharepoint_drive_id": drive_id,
                "sharepoint_folder_id": folder_id,
                "sharepoint_folder_name": folder_name,
                "canonical_filename": target_name,
                "sharepoint_web_url": web_url,
            }
        )
        document.new_filename = target_name
        document.original_filename = target_name
        document.notes = json.dumps(notes, ensure_ascii=True)
        document.sharepoint_copy_status = "done"
        document.sharepoint_copy_last_error = None
        document.sharepoint_copy_last_attempt_at = datetime.now(UTC)
        document.sharepoint_copy_next_retry_at = None
        document.sharepoint_copy_attempts = int(document.sharepoint_copy_attempts or 0) + 1
        if document.mime_type in {None, "", "application/octet-stream"} and path.suffix.lower() == ".pdf":
            document.mime_type = "application/pdf"
        db.flush()
        return True
    except Exception as exc:  # noqa: BLE001
        document.sharepoint_copy_status = "failed"
        document.sharepoint_copy_last_error = str(exc)[:600]
        document.sharepoint_copy_last_attempt_at = datetime.now(UTC)
        document.sharepoint_copy_next_retry_at = datetime.now(UTC)
        document.sharepoint_copy_attempts = int(document.sharepoint_copy_attempts or 0) + 1
        logger.warning("sharepoint scheine upload failed document_id=%s: %s", document.id, exc)
        return False


def upload_pending_contractor_scheine(
    db: Session,
    contractor: Contractor,
    *,
    limit: int = 50,
) -> dict[str, int]:
    """Upload local scheine documents that are not yet linked in SharePoint."""
    rows = db.execute(
        select(Document, DocumentType)
        .join(DocumentType, Document.document_type_id == DocumentType.id)
        .where(
            Document.owner_kind == OwnerKind.contractor.value,
            Document.owner_id == contractor.id,
            Document.deleted_at.is_(None),
            or_(
                Document.sharepoint_copy_status.is_(None),
                Document.sharepoint_copy_status != "done",
            ),
        )
        .order_by(Document.created_at.asc())
        .limit(limit)
    ).all()
    uploaded = 0
    failed = 0
    skipped = 0
    for document, document_type in rows:
        storage = str(document_type.storage_data_table or document_type.storage_target_table or "").strip().lower()
        if storage != "documents":
            skipped += 1
            continue
        if upload_scheine_document_to_sharepoint(
            db,
            document=document,
            contractor=contractor,
            document_type=document_type,
        ):
            uploaded += 1
        else:
            failed += 1
    if uploaded or failed:
        db.flush()
    return {"uploaded": uploaded, "failed": failed, "skipped": skipped}
