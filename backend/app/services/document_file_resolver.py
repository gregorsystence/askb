"""Project-wide file path resolution: DB file_path + filename + physical is_file check."""
from __future__ import annotations

import mimetypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.models.document import Document
from app.models.document_invoice import DocumentInvoice
from app.models.documents_email import DocumentsEmailAttachment

# Strict mode: legacy document_id fallback disabled after DB backfill.
ALLOW_LEGACY_INVOICE_RESOLVE = False


@dataclass
class ResolvedFile:
    path: Path | None
    exists: bool
    source: str
    display_filename: str
    mime_type: str | None = None
    size_bytes: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path) if self.path else None,
            "exists": self.exists,
            "source": self.source,
            "display_filename": self.display_filename,
            "mime_type": self.mime_type,
            "size_bytes": self.size_bytes,
        }


def _filename_from_row(*, new_filename: str | None, original_filename: str | None, path: Path | None) -> str:
    for candidate in (new_filename, original_filename):
        text = str(candidate or "").strip()
        if text:
            return text
    if path is not None:
        return path.name
    return "document.pdf"


def _resolve_path_on_disk(path_str: str, *, source: str) -> ResolvedFile:
    path = Path(path_str)
    if path.is_file():
        size = path.stat().st_size
        return ResolvedFile(
            path=path,
            exists=True,
            source=source,
            display_filename=path.name,
            size_bytes=size,
        )
    return ResolvedFile(
        path=path,
        exists=False,
        source=source,
        display_filename=path.name if path_str else "document.pdf",
    )


def resolve_document_file(row: Document, *, db: Session | None = None) -> ResolvedFile:
    path_str = str(row.file_path or "").strip()
    if path_str:
        base = _resolve_path_on_disk(path_str, source="documents.file_path")
        if base.exists:
            base.display_filename = _filename_from_row(
                new_filename=row.new_filename,
                original_filename=row.original_filename,
                path=base.path,
            )
            base.mime_type = row.mime_type
            return base
    if db is not None:
        from app.services.document_scheine_paths import resolve_scheine_fallback_path

        fallback_path, fallback_source = resolve_scheine_fallback_path(row)
        if fallback_path is not None and fallback_path.is_file():
            size = fallback_path.stat().st_size
            return ResolvedFile(
                path=fallback_path,
                exists=True,
                source=fallback_source,
                display_filename=_filename_from_row(
                    new_filename=row.new_filename,
                    original_filename=row.original_filename,
                    path=fallback_path,
                ),
                mime_type=row.mime_type,
                size_bytes=size,
            )
    if not path_str:
        return ResolvedFile(path=None, exists=False, source="no_path", display_filename="document.pdf", mime_type=row.mime_type)
    base = _resolve_path_on_disk(path_str, source="documents.file_path")
    base.display_filename = _filename_from_row(
        new_filename=row.new_filename,
        original_filename=row.original_filename,
        path=base.path,
    )
    base.mime_type = row.mime_type
    return base


def resolve_invoice_file(
    db: Session,
    row: DocumentInvoice,
    *,
    document: Document | None = None,
    allow_legacy: bool | None = None,
) -> ResolvedFile:
    legacy_ok = ALLOW_LEGACY_INVOICE_RESOLVE if allow_legacy is None else allow_legacy
    invoice_path = str(row.file_path or "").strip()
    if invoice_path:
        resolved = _resolve_path_on_disk(invoice_path, source="documents_invoices.file_path")
        resolved.display_filename = _filename_from_row(
            new_filename=row.new_filename,
            original_filename=row.original_filename,
            path=resolved.path,
        )
        resolved.mime_type = row.mime_type
        return resolved

    if not legacy_ok:
        return ResolvedFile(
            path=None,
            exists=False,
            source="no_path",
            display_filename=_filename_from_row(new_filename=row.new_filename, original_filename=row.original_filename, path=None),
            mime_type=row.mime_type,
        )

    doc = document
    if doc is None and row.document_id:
        doc = db.get(Document, row.document_id)
    if doc and doc.deleted_at is None:
        doc_path = str(doc.file_path or "").strip()
        if doc_path:
            resolved = _resolve_path_on_disk(doc_path, source="documents.file_path")
            resolved.display_filename = _filename_from_row(
                new_filename=row.new_filename or doc.new_filename,
                original_filename=row.original_filename or doc.original_filename,
                path=resolved.path,
            )
            resolved.mime_type = row.mime_type or doc.mime_type
            return resolved

    return ResolvedFile(
        path=None,
        exists=False,
        source="no_path",
        display_filename=_filename_from_row(new_filename=row.new_filename, original_filename=row.original_filename, path=None),
        mime_type=row.mime_type,
    )


def classify_invoice_file_status(row: DocumentInvoice, resolved: ResolvedFile) -> str:
    if resolved.exists:
        if resolved.source == "documents.file_path" and not str(row.file_path or "").strip():
            return "path_only_on_document"
        return "ok"
    if resolved.path is not None:
        return "missing_file"
    if row.document_id and ALLOW_LEGACY_INVOICE_RESOLVE:
        return "path_only_on_document"
    return "no_path"


def effective_media_type(resolved: ResolvedFile) -> str:
    mime = str(resolved.mime_type or "").strip().lower()
    name = str(resolved.display_filename or resolved.path.name if resolved.path else "").lower()
    if name.endswith(".pdf") and (not mime or mime == "application/octet-stream"):
        return "application/pdf"
    if mime:
        return resolved.mime_type or "application/octet-stream"
    guessed, _ = mimetypes.guess_type(name)
    return guessed or "application/octet-stream"


def build_file_response(
    resolved: ResolvedFile,
    *,
    not_found_detail: str = "File missing on server",
) -> FileResponse:
    if not resolved.exists or resolved.path is None or not resolved.path.is_file():
        raise HTTPException(status_code=404, detail=not_found_detail)
    media_type = effective_media_type(resolved)
    filename = resolved.display_filename
    headers: dict[str, str] | None = None
    if media_type == "application/pdf":
        safe_name = filename.replace('"', "")
        headers = {"Content-Disposition": f'inline; filename="{safe_name}"'}
    return FileResponse(
        path=str(resolved.path),
        filename=filename,
        media_type=media_type,
        headers=headers,
    )


def resolve_mailbox_attachment_file(
    db: Session,
    att: DocumentsEmailAttachment,
    *,
    viewer_kind: str,
    storage_ref_id: Any = None,
    document_id: Any = None,
    invoice_row: DocumentInvoice | None = None,
    document_row: Document | None = None,
) -> ResolvedFile:
    if viewer_kind == "invoice" and storage_ref_id:
        invoice = invoice_row or db.get(DocumentInvoice, storage_ref_id)
        if invoice and invoice.deleted_at is None:
            doc = document_row
            if doc is None and invoice.document_id:
                doc = db.get(Document, invoice.document_id)
            resolved = resolve_invoice_file(db, invoice, document=doc)
            if not resolved.display_filename or resolved.display_filename == "document.pdf":
                resolved.display_filename = att.attachment_name or resolved.display_filename
            if not resolved.mime_type:
                resolved.mime_type = att.mime_type
            return resolved

    doc_id = document_id or att.document_id
    if doc_id:
        doc = document_row or db.get(Document, doc_id)
        if doc and doc.deleted_at is None:
            resolved = resolve_document_file(doc, db=db)
            if not resolved.display_filename or resolved.display_filename == "document.pdf":
                resolved.display_filename = att.attachment_name or resolved.display_filename
            if not resolved.mime_type:
                resolved.mime_type = att.mime_type
            return resolved

    path_str = str(getattr(att, "storage_path", "") or "").strip()
    if path_str:
        resolved = _resolve_path_on_disk(path_str, source="documents_email_attachments.storage_path")
        resolved.display_filename = _filename_from_row(
            new_filename=None,
            original_filename=att.attachment_name,
            path=resolved.path,
        )
        resolved.mime_type = att.mime_type
        return resolved

    return ResolvedFile(
        path=None,
        exists=False,
        source="no_path",
        display_filename=att.attachment_name or "attachment",
        mime_type=att.mime_type,
    )
