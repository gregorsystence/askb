"""Audit and repair local file paths for Scheine (storage_data_table=documents)."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.document import Document, DocumentType
from app.services import document_file_resolver as file_resolver
from app.services.ingestion_sources import get_ingestion_source
from app.services.invoice_file_storage import storage_roots


def _parse_notes(raw: str | None) -> dict[str, Any]:
    try:
        notes = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return notes if isinstance(notes, dict) else {}


def _hash_prefix(content_hash: str | None) -> str | None:
    text = str(content_hash or "").strip().lower()
    if len(text) < 12:
        return None
    return text[:12]


def find_committed_path_by_hash(content_hash: str | None) -> Path | None:
    prefix = _hash_prefix(content_hash)
    if not prefix:
        return None
    root = storage_roots()["committed_documents"]
    if not root.exists():
        return None
    for path in root.rglob(f"{prefix}_*"):
        if path.is_file():
            return path
    return None


def find_contractors_path_by_filename(filename: str | None) -> Path | None:
    name = str(filename or "").strip()
    if not name:
        return None
    root = storage_roots()["contractors"]
    if not root.exists():
        return None
    direct = root / name
    if direct.is_file():
        return direct
    for path in root.rglob(name):
        if path.is_file():
            return path
    return None


def resolve_scheine_fallback_path(row: Document) -> tuple[Path | None, str]:
    notes = _parse_notes(row.notes)
    canonical = str(notes.get("canonical_filename") or "").strip()
    for candidate in (canonical, row.new_filename, row.original_filename):
        found = find_contractors_path_by_filename(str(candidate or "").strip() or None)
        if found is not None:
            return found, "contractors.canonical_filename"
    found = find_committed_path_by_hash(row.content_hash)
    if found is not None:
        return found, "committed.documents.content_hash"
    return None, "no_fallback"


def classify_document_file_status(row: Document, resolved: file_resolver.ResolvedFile) -> str:
    if resolved.exists:
        if resolved.source != "documents.file_path":
            return "ok_fallback"
        return "ok"
    if resolved.path is not None:
        return "missing_file"
    return "no_path"


def _scheine_stmt():
    return (
        select(Document, DocumentType)
        .join(DocumentType, DocumentType.id == Document.document_type_id)
        .where(
            Document.deleted_at.is_(None),
            DocumentType.deleted_at.is_(None),
            or_(
                DocumentType.storage_data_table.in_(["documents_suscheine", "documents"]),
                (DocumentType.storage_data_table.is_(None)) & (DocumentType.storage_target_table.in_(["documents_suscheine", "documents"])),
            ),
        )
        .order_by(Document.created_at.desc())
    )


def audit_scheine_paths(
    db: Session,
    *,
    sample_limit: int = 500,
    check_sharepoint: bool = False,
) -> dict[str, Any]:
    rows = db.execute(_scheine_stmt().limit(sample_limit)).all()
    source = get_ingestion_source() if check_sharepoint else None
    issues: list[dict[str, Any]] = []
    ok = 0
    for doc, dtype in rows:
        resolved = file_resolver.resolve_document_file(doc, db=db)
        status = classify_document_file_status(doc, resolved)
        notes = _parse_notes(doc.notes)
        canonical = str(notes.get("canonical_filename") or "").strip()
        basename = Path(str(doc.file_path or "")).name if doc.file_path else ""
        row_issues: list[str] = []
        if status == "no_path":
            row_issues.append("missing_path")
        elif status == "missing_file":
            row_issues.append("missing_on_disk")
        if canonical and basename and canonical != basename:
            row_issues.append("filename_mismatch")
        sp_name: str | None = None
        drive_id = str(notes.get("sharepoint_drive_id") or "").strip()
        item_id = str(doc.sharepoint_item_id or notes.get("sharepoint_item_id") or "").strip()
        if check_sharepoint and source and drive_id and item_id:
            try:
                info = source.get_file_info(drive_id, item_id)
                sp_name = str(getattr(info, "name", "") or "").strip() or None
                if sp_name and basename and sp_name != basename:
                    row_issues.append("sharepoint_name_mismatch")
            except Exception as exc:
                row_issues.append(f"sharepoint_lookup_failed:{exc}")
        fallback_path, fallback_source = resolve_scheine_fallback_path(doc)
        repair_candidate = None
        if row_issues and fallback_path is not None:
            repair_candidate = {"path": str(fallback_path), "source": fallback_source}
        if not row_issues:
            ok += 1
        else:
            issues.append(
                {
                    "document_id": str(doc.id),
                    "document_type_code": dtype.code,
                    "file_path": doc.file_path,
                    "resolved_file_path": str(resolved.path) if resolved.path else None,
                    "file_status": status,
                    "resolved_source": resolved.source,
                    "canonical_filename": canonical or None,
                    "basename": basename or None,
                    "sharepoint_filename": sp_name,
                    "issues": row_issues,
                    "repair_candidate": repair_candidate,
                }
            )
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "summary": {
            "rows_checked": len(rows),
            "ok": ok,
            "with_issues": len(issues),
        },
        "issues": issues,
    }


def repair_scheine_path(db: Session, row: Document, *, apply: bool = False) -> dict[str, Any]:
    resolved = file_resolver.resolve_document_file(row, db=db)
    if resolved.exists and resolved.source == "documents.file_path":
        return {"document_id": str(row.id), "action": "skipped_ok", "applied": False}
    fallback_path, fallback_source = resolve_scheine_fallback_path(row)
    if fallback_path is None or not fallback_path.is_file():
        return {"document_id": str(row.id), "action": "no_repair_candidate", "applied": False}
    notes = _parse_notes(row.notes)
    previous_path = row.file_path
    target_name = fallback_path.name
    sp_name = None
    drive_id = str(notes.get("sharepoint_drive_id") or "").strip()
    item_id = str(row.sharepoint_item_id or notes.get("sharepoint_item_id") or "").strip()
    if drive_id and item_id:
        try:
            info = get_ingestion_source().get_file_info(drive_id, item_id)
            sp_name = str(getattr(info, "name", "") or "").strip() or None
        except Exception:
            sp_name = None
    display_name = sp_name or str(notes.get("canonical_filename") or "").strip() or target_name
    meta = {
        "document_id": str(row.id),
        "action": "repair_file_path",
        "previous_file_path": previous_path,
        "new_file_path": str(fallback_path),
        "fallback_source": fallback_source,
        "new_original_filename": display_name,
        "applied": False,
    }
    if not apply:
        return meta
    notes["previous_file_path"] = previous_path
    notes["filename_repaired_at"] = datetime.now(UTC).isoformat()
    notes["filename_repair_source"] = fallback_source
    row.file_path = str(fallback_path)
    row.original_filename = display_name
    if not row.new_filename:
        row.new_filename = target_name
    row.notes = json.dumps(notes, ensure_ascii=True)
    meta["applied"] = True
    return meta


def repair_scheine_paths_batch(
    db: Session,
    *,
    limit: int = 500,
    apply: bool = False,
) -> dict[str, Any]:
    rows = db.execute(_scheine_stmt().limit(limit)).all()
    results: list[dict[str, Any]] = []
    applied = 0
    for doc, _dtype in rows:
        result = repair_scheine_path(db, doc, apply=apply)
        results.append(result)
        if result.get("applied"):
            applied += 1
    if apply:
        db.commit()
    else:
        db.rollback()
    return {
        "apply": apply,
        "rows_checked": len(rows),
        "applied_count": applied,
        "results": results,
    }
