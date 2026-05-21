"""SharePoint/DB filename sync service for committed documents."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, UTC
from typing import Any
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.models._base import OwnerKind
from app.models.contractor import Contractor
from app.models.document import Document, DocumentType
from app.services.contractor_sharepoint_folders import upload_scheine_document_to_sharepoint
from app.services.document_import import _build_target_filename
from app.services.ingestion_sources import get_ingestion_source


@dataclass
class RenameSyncCandidate:
    document_id: UUID
    contractor_name: str
    sharepoint_drive_id: str
    sharepoint_item_id: str
    db_filename: str
    sharepoint_filename: str | None
    target_name: str
    can_apply: bool
    issue: str | None = None


def _target_name(doc: Document, dtype: DocumentType, contractor_name: str) -> str:
    issue = doc.valid_from or doc.valid_until or date.today()
    return _build_target_filename(
        issue,
        dtype.label_de or dtype.code or "schein",
        contractor_name,
        page_index=doc.page_index,
        page_count=doc.page_count,
    )


def _base_rows(db: Session, after_document_id: UUID | None = None) -> list[tuple[Document, DocumentType, Contractor]]:
    stmt: Select = (
        select(Document, DocumentType, Contractor)
        .join(DocumentType, Document.document_type_id == DocumentType.id)
        .join(
            Contractor,
            (Document.owner_kind == OwnerKind.contractor.value) & (Document.owner_id == Contractor.id),
        )
        .where(Document.deleted_at.is_(None))
        .where(Document.sharepoint_item_id.is_not(None))
        .order_by(Document.created_at.asc(), Document.id.asc())
    )
    rows = db.execute(stmt).all()
    if not after_document_id:
        return rows
    filtered: list[tuple[Document, DocumentType, Contractor]] = []
    start = False
    for row in rows:
        doc = row[0]
        if not start:
            if doc.id == after_document_id:
                start = True
            continue
        filtered.append(row)
    return filtered


def preview_candidates(
    db: Session,
    *,
    limit: int = 200,
    after_document_id: UUID | None = None,
) -> list[RenameSyncCandidate]:
    source = get_ingestion_source()
    out: list[RenameSyncCandidate] = []
    for doc, dtype, contractor in _base_rows(db, after_document_id=after_document_id):
        notes_raw = doc.notes or "{}"
        try:
            notes = json.loads(notes_raw)
        except json.JSONDecodeError:
            notes = {}
        drive_id = str(notes.get("sharepoint_drive_id") or "").strip()
        item_id = str(doc.sharepoint_item_id or "").strip()
        target_name = _target_name(doc, dtype, contractor.contractor_name)
        db_filename = doc.original_filename or ""
        if not drive_id or not item_id:
            out.append(
                RenameSyncCandidate(
                    document_id=doc.id,
                    contractor_name=contractor.contractor_name,
                    sharepoint_drive_id=drive_id,
                    sharepoint_item_id=item_id,
                    db_filename=db_filename,
                    sharepoint_filename=None,
                    target_name=target_name,
                    can_apply=False,
                    issue="missing_sharepoint_linkage",
                )
            )
        else:
            sharepoint_name = None
            issue = None
            can_apply = True
            try:
                info = source.get_file_info(drive_id, item_id)
                sharepoint_name = info.name
            except Exception as exc:  # noqa: BLE001
                can_apply = False
                issue = f"sharepoint_lookup_failed: {exc}"
            out.append(
                RenameSyncCandidate(
                    document_id=doc.id,
                    contractor_name=contractor.contractor_name,
                    sharepoint_drive_id=drive_id,
                    sharepoint_item_id=item_id,
                    db_filename=db_filename,
                    sharepoint_filename=sharepoint_name,
                    target_name=target_name,
                    can_apply=can_apply,
                    issue=issue,
                )
            )
        if len(out) >= limit:
            break
    return out


def apply_sync(
    db: Session,
    *,
    document_ids: list[UUID] | None = None,
    limit: int = 200,
    after_document_id: UUID | None = None,
) -> dict[str, Any]:
    source = get_ingestion_source()
    candidates = preview_candidates(db, limit=limit, after_document_id=after_document_id)
    if document_ids:
        wanted = {str(x) for x in document_ids}
        candidates = [c for c in candidates if str(c.document_id) in wanted]

    applied = 0
    skipped = 0
    failed = 0
    results: list[dict[str, Any]] = []
    now_iso = datetime.now(tz=UTC).isoformat()

    for c in candidates:
        row = {
            "document_id": str(c.document_id),
            "contractor_name": c.contractor_name,
            "db_filename_before": c.db_filename,
            "sharepoint_filename_before": c.sharepoint_filename,
            "target_name": c.target_name,
            "status": "skipped",
            "message": "",
        }
        if not c.can_apply:
            if c.issue == "missing_sharepoint_linkage":
                doc = db.get(Document, c.document_id)
                dtype = db.get(DocumentType, doc.document_type_id) if doc else None
                contractor = db.execute(
                    select(Contractor).where(Contractor.id == doc.owner_id)
                ).scalar_one_or_none() if doc and doc.owner_id else None
                if doc and dtype and contractor and upload_scheine_document_to_sharepoint(
                    db, document=doc, contractor=contractor, document_type=dtype
                ):
                    applied += 1
                    row["status"] = "applied"
                    row["message"] = "uploaded_to_contractor_folder"
                else:
                    failed += 1
                    row["status"] = "failed"
                    row["message"] = c.issue or "upload_failed"
                results.append(row)
                continue
            skipped += 1
            row["message"] = c.issue or "candidate_not_applicable"
            results.append(row)
            continue

        if c.sharepoint_filename == c.target_name and c.db_filename == c.target_name:
            doc = db.get(Document, c.document_id)
            if doc:
                try:
                    info = source.get_file_info(c.sharepoint_drive_id, c.sharepoint_item_id)
                    try:
                        notes = json.loads(doc.notes or "{}")
                    except json.JSONDecodeError:
                        notes = {}
                    notes["canonical_filename"] = c.target_name
                    notes["filename_sync_at"] = now_iso
                    notes["sharepoint_web_url"] = str(getattr(info, "web_url", "") or notes.get("sharepoint_web_url") or "")
                    notes["sharepoint_drive_id"] = c.sharepoint_drive_id
                    doc.notes = json.dumps(notes, ensure_ascii=True)
                    doc.original_filename = c.target_name
                    applied += 1
                    row["status"] = "applied"
                    row["message"] = "already_synced_link_refreshed"
                    results.append(row)
                    continue
                except Exception as exc:  # noqa: BLE001
                    skipped += 1
                    row["message"] = f"already_synced_link_refresh_failed: {exc}"
                    results.append(row)
                    continue
            skipped += 1
            row["message"] = "already_synced"
            results.append(row)
            continue

        try:
            source.rename_file(c.sharepoint_drive_id, c.sharepoint_item_id, c.target_name)
            doc = db.get(Document, c.document_id)
            if doc:
                info = source.get_file_info(c.sharepoint_drive_id, c.sharepoint_item_id)
                doc.original_filename = c.target_name
                try:
                    notes = json.loads(doc.notes or "{}")
                except json.JSONDecodeError:
                    notes = {}
                notes["canonical_filename"] = c.target_name
                notes["filename_sync_at"] = now_iso
                notes["sharepoint_web_url"] = str(getattr(info, "web_url", "") or notes.get("sharepoint_web_url") or "")
                notes["sharepoint_drive_id"] = c.sharepoint_drive_id
                doc.notes = json.dumps(notes, ensure_ascii=True)
            applied += 1
            row["status"] = "applied"
            row["message"] = "renamed_and_db_synced"
            results.append(row)
        except Exception as exc:  # noqa: BLE001
            doc = db.get(Document, c.document_id)
            dtype = db.get(DocumentType, doc.document_type_id) if doc else None
            contractor = db.execute(
                select(Contractor).where(Contractor.id == doc.owner_id)
            ).scalar_one_or_none() if doc and doc.owner_id else None
            if doc and dtype and contractor and upload_scheine_document_to_sharepoint(
                db, document=doc, contractor=contractor, document_type=dtype
            ):
                applied += 1
                row["status"] = "applied"
                row["message"] = f"rename_failed_upload_ok: {exc}"
            else:
                failed += 1
                row["status"] = "failed"
                row["message"] = str(exc)
            results.append(row)

    pending_rows = db.execute(
        select(Document, DocumentType, Contractor)
        .join(DocumentType, Document.document_type_id == DocumentType.id)
        .join(
            Contractor,
            (Document.owner_kind == OwnerKind.contractor.value) & (Document.owner_id == Contractor.id),
        )
        .where(Document.deleted_at.is_(None))
        .where(
            (Document.sharepoint_copy_status.is_(None)) | (Document.sharepoint_copy_status != "done")
        )
        .order_by(Document.created_at.asc())
        .limit(max(0, limit - len(results)))
    ).all()
    for doc, dtype, contractor in pending_rows:
        row = {
            "document_id": str(doc.id),
            "contractor_name": contractor.contractor_name,
            "db_filename_before": doc.original_filename or "",
            "sharepoint_filename_before": None,
            "target_name": _target_name(doc, dtype, contractor.contractor_name),
            "status": "skipped",
            "message": "",
        }
        storage = str(dtype.storage_data_table or dtype.storage_target_table or "").strip().lower()
        if storage != "documents":
            skipped += 1
            row["message"] = "not_scheine_storage"
            results.append(row)
            continue
        if upload_scheine_document_to_sharepoint(
            db, document=doc, contractor=contractor, document_type=dtype
        ):
            applied += 1
            row["status"] = "applied"
            row["message"] = "pending_upload_ok"
        else:
            failed += 1
            row["status"] = "failed"
            row["message"] = "pending_upload_failed"
        results.append(row)

    db.commit()
    return {
        "applied": applied,
        "skipped": skipped,
        "failed": failed,
        "results": results,
    }
