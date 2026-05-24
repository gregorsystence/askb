"""Invoice file path resolution, audit, backfill, and safe delete helpers."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.document import Document
from app.models.document_invoice import DocumentInvoice
from app.models.documents_email import DocumentsEmail, DocumentsEmailAttachment
from app.models.mail_storage import MailStorage, MailStorageAttachment
from app.services import document_file_resolver as file_resolver


def _normalize_invoice_nr(value: str | None) -> str:
    return re.sub(r"\s+", "", str(value or "").strip().lower())


def storage_roots(db: Session | None = None) -> dict[str, Path]:
    from app.services.document_storage_path_registry import (
        get_document_storage_path_config,
        resolve_path_template,
    )

    def _root_for(ort: str) -> Path:
        cfg = get_document_storage_path_config(db, ort=ort)
        template = cfg.local_path_template if cfg else ""
        return Path(resolve_path_template(template))

    return {
        "rechnungseingang": _root_for("rechnungseingang_root"),
        "committed_documents": _root_for("committed_documents_base"),
        "contractors": _root_for("contractors_root"),
    }


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass
class ResolvedInvoiceFile:
    path: Path | None
    source: str
    exists: bool = False
    size_bytes: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path) if self.path else None,
            "source": self.source,
            "exists": self.exists,
            "size_bytes": self.size_bytes,
        }


def resolve_invoice_file(
    db: Session,
    row: DocumentInvoice,
    *,
    document: Document | None = None,
    allow_legacy: bool | None = None,
) -> ResolvedInvoiceFile:
    resolved = file_resolver.resolve_invoice_file(db, row, document=document, allow_legacy=allow_legacy)
    return ResolvedInvoiceFile(
        path=resolved.path,
        source=resolved.source,
        exists=resolved.exists,
        size_bytes=resolved.size_bytes,
    )


def classify_row_status(row: DocumentInvoice, resolved: ResolvedInvoiceFile) -> str:
    adapter = file_resolver.ResolvedFile(
        path=resolved.path,
        exists=resolved.exists,
        source=resolved.source,
        display_filename="",
        size_bytes=resolved.size_bytes,
    )
    return file_resolver.classify_invoice_file_status(row, adapter)


def find_mail_links(db: Session, *, invoice: DocumentInvoice) -> list[dict[str, Any]]:
    links: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _append(att: DocumentsEmailAttachment, email: DocumentsEmail) -> None:
        key = f"{email.id}:{att.id}"
        if key in seen:
            return
        seen.add(key)
        links.append(
            {
                "email_id": str(email.id),
                "attachment_id": str(att.id),
                "subject": email.subject,
                "mailbox": email.mailbox,
                "message_id_o365": email.message_id_o365,
            }
        )

    if invoice.document_id:
        stmt = select(DocumentsEmailAttachment, DocumentsEmail).join(
            DocumentsEmail,
            DocumentsEmail.id == DocumentsEmailAttachment.email_id,
        ).where(DocumentsEmailAttachment.document_id == invoice.document_id)
        for att, email in db.execute(stmt).all():
            _append(att, email)

    if invoice.content_hash:
        stmt = select(DocumentsEmailAttachment, DocumentsEmail).join(
            DocumentsEmail,
            DocumentsEmail.id == DocumentsEmailAttachment.email_id,
        ).where(DocumentsEmailAttachment.file_hash == invoice.content_hash)
        for att, email in db.execute(stmt).all():
            _append(att, email)

    if invoice.source_email_id:
        email = db.get(DocumentsEmail, invoice.source_email_id)
        if email is not None and email.deleted_at is None:
            att_rows = db.execute(
                select(DocumentsEmailAttachment).where(DocumentsEmailAttachment.email_id == email.id)
            ).scalars().all()
            for att in att_rows:
                _append(att, email)

    if invoice.source_stage_item_id:
        storage_ids = db.execute(
            select(MailStorage.id).where(MailStorage.source_stage_item_id == invoice.source_stage_item_id)
        ).scalars().all()
        if storage_ids:
            stmt = select(DocumentsEmail).where(DocumentsEmail.source_storage_id.in_(storage_ids))
            for email in db.execute(stmt).scalars().all():
                att_rows = db.execute(
                    select(DocumentsEmailAttachment).where(DocumentsEmailAttachment.email_id == email.id)
                ).scalars().all()
                for att in att_rows:
                    _append(att, email)

    return links


def duplicate_group_key(row: DocumentInvoice) -> str:
    content_hash = str(row.content_hash or "").strip()
    if content_hash:
        return f"hash:{content_hash}"
    nr = _normalize_invoice_nr(row.invoice_nr)
    date_val = row.invoice_date.isoformat() if row.invoice_date else ""
    sender = str(row.sender_type or "").strip()
    sender_ref = str(row.sender_reference_id or "").strip()
    if nr and date_val:
        return f"biz:{sender}:{sender_ref}:{nr}:{date_val}"
    return f"id:{row.id}"


@dataclass
class InvoiceAuditRow:
    invoice_id: str
    invoice_nr: str | None
    invoice_date: str | None
    deleted_at: str | None
    document_id: str | None
    file_path: str | None
    new_filename: str | None
    original_filename: str | None
    content_hash: str | None
    resolved: ResolvedInvoiceFile
    status: str
    duplicate_group: str
    mail_links: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "invoice_id": self.invoice_id,
            "invoice_nr": self.invoice_nr,
            "invoice_date": self.invoice_date,
            "deleted_at": self.deleted_at,
            "document_id": self.document_id,
            "file_path": self.file_path,
            "new_filename": self.new_filename,
            "original_filename": self.original_filename,
            "content_hash": self.content_hash,
            "resolved_path": self.resolved.as_dict(),
            "status": self.status,
            "duplicate_group": self.duplicate_group,
            "mail_links": self.mail_links,
        }


def audit_invoice_rows(
    db: Session,
    *,
    include_deleted: bool = False,
    verify_hash: bool = False,
) -> dict[str, Any]:
    stmt = select(DocumentInvoice).order_by(DocumentInvoice.created_at.desc())
    if not include_deleted:
        stmt = stmt.where(DocumentInvoice.deleted_at.is_(None))
    rows = db.execute(stmt).scalars().all()

    doc_ids = [row.document_id for row in rows if row.document_id]
    docs_by_id: dict[UUID, Document] = {}
    if doc_ids:
        docs = db.execute(select(Document).where(Document.id.in_(doc_ids))).scalars().all()
        docs_by_id = {doc.id: doc for doc in docs}

    audit_rows: list[InvoiceAuditRow] = []
    status_counts: dict[str, int] = {}
    referenced_paths: set[str] = set()

    for row in rows:
        doc = docs_by_id.get(row.document_id) if row.document_id else None
        resolved = resolve_invoice_file(db, row, document=doc)
        status = classify_row_status(row, resolved)
        if verify_hash and resolved.exists and resolved.path and row.content_hash:
            actual = file_hash(resolved.path)
            if actual != str(row.content_hash):
                status = "hash_mismatch"
        status_counts[status] = status_counts.get(status, 0) + 1
        if resolved.path and resolved.exists:
            referenced_paths.add(str(resolved.path.resolve()))
        audit_rows.append(
            InvoiceAuditRow(
                invoice_id=str(row.id),
                invoice_nr=row.invoice_nr,
                invoice_date=row.invoice_date.isoformat() if row.invoice_date else None,
                deleted_at=row.deleted_at.isoformat() if row.deleted_at else None,
                document_id=str(row.document_id) if row.document_id else None,
                file_path=row.file_path,
                new_filename=row.new_filename,
                original_filename=row.original_filename,
                content_hash=row.content_hash,
                resolved=resolved,
                status=status,
                duplicate_group=duplicate_group_key(row),
                mail_links=find_mail_links(db, invoice=row),
            )
        )

    orphan_files = scan_orphan_invoice_files(referenced_paths)
    duplicate_groups: dict[str, list[str]] = {}
    for item in audit_rows:
        duplicate_groups.setdefault(item.duplicate_group, []).append(item.invoice_id)

    multi_groups = {k: v for k, v in duplicate_groups.items() if len(v) > 1}

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "summary": {
            "rows_checked": len(audit_rows),
            "status_counts": status_counts,
            "duplicate_groups": len(multi_groups),
            "referenced_files": len(referenced_paths),
            "orphan_file_count": len(orphan_files),
        },
        "rows": [row.as_dict() for row in audit_rows],
        "missing_files": [row.as_dict() for row in audit_rows if row.status in {"missing_file", "no_path", "path_only_on_document"} and not row.resolved.exists],
        "duplicate_groups": multi_groups,
        "orphan_files": orphan_files[:500],
        "roots": {k: str(v) for k, v in storage_roots().items()},
    }


def scan_orphan_invoice_files(referenced_paths: set[str]) -> list[str]:
    orphans: list[str] = []
    roots = storage_roots()
    for key in ("rechnungseingang", "committed_documents"):
        root = roots[key]
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if path.suffix.lower() not in {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
                continue
            resolved = str(path.resolve())
            if resolved not in referenced_paths:
                orphans.append(resolved)
    return orphans


def find_orphan_file_by_hash(content_hash: str, *, exclude_paths: set[str] | None = None) -> Path | None:
    token = str(content_hash or "").strip()
    if not token:
        return None
    excluded = exclude_paths or set()
    for path_str in scan_orphan_invoice_files(set()):
        if path_str in excluded:
            continue
        try:
            if file_hash(Path(path_str)) == token:
                return Path(path_str)
        except OSError:
            continue
    return None


def apply_path_fields_from_file(row: DocumentInvoice, path: Path, *, document: Document | None = None) -> list[str]:
    changed: list[str] = []
    path_str = str(path)
    if row.file_path != path_str:
        row.file_path = path_str
        changed.append("file_path")
    name = path.name
    if not row.new_filename:
        row.new_filename = name
        changed.append("new_filename")
    if not row.original_filename:
        row.original_filename = (document.original_filename if document and document.original_filename else name)
        changed.append("original_filename")
    if row.mime_type is None:
        row.mime_type = (document.mime_type if document and document.mime_type else "application/pdf")
        changed.append("mime_type")
    try:
        size = path.stat().st_size
        if row.size_bytes is None:
            row.size_bytes = size
            changed.append("size_bytes")
    except OSError:
        pass
    if not row.content_hash:
        try:
            row.content_hash = file_hash(path)
            changed.append("content_hash")
        except OSError:
            pass
    return changed


def backfill_invoice_file_fields(db: Session, row: DocumentInvoice, *, document: Document | None = None) -> dict[str, Any]:
    doc = document
    if doc is None and row.document_id:
        doc = db.get(Document, row.document_id)
    resolved = resolve_invoice_file(db, row, document=doc)
    if resolved.exists and resolved.path:
        changed = apply_path_fields_from_file(row, resolved.path, document=doc)
        return {"status": "updated" if changed else "already_ok", "changed_fields": changed, "path": str(resolved.path)}
    if doc and doc.deleted_at is None:
        doc_path = str(doc.file_path or "").strip()
        if doc_path:
            path = Path(doc_path)
            if path.is_file():
                changed = apply_path_fields_from_file(row, path, document=doc)
                return {"status": "updated_from_document" if changed else "already_ok", "changed_fields": changed, "path": doc_path}
    return {"status": "missing_file", "changed_fields": [], "path": None}


def count_path_references(db: Session, *, path: str, exclude_invoice_id: UUID | None = None) -> int:
    path_norm = str(path or "").strip()
    if not path_norm:
        return 0
    count = 0
    inv_stmt = select(DocumentInvoice.id).where(
        DocumentInvoice.deleted_at.is_(None),
        DocumentInvoice.file_path == path_norm,
    )
    if exclude_invoice_id:
        inv_stmt = inv_stmt.where(DocumentInvoice.id != exclude_invoice_id)
    count += len(db.execute(inv_stmt).scalars().all())
    doc_stmt = select(Document.id).where(
        Document.deleted_at.is_(None),
        Document.file_path == path_norm,
    )
    count += len(db.execute(doc_stmt).scalars().all())
    return count


def hard_delete_invoice_mail_chain(db: Session, row: DocumentInvoice) -> dict[str, Any]:
    from sqlalchemy import delete

    mail_links = find_mail_links(db, invoice=row)
    email_ids: set[UUID] = {UUID(link["email_id"]) for link in mail_links}
    emails_hard_deleted = 0
    for email_id in email_ids:
        email = db.get(DocumentsEmail, email_id)
        if email is not None:
            db.delete(email)
            emails_hard_deleted += 1

    mail_storage_deleted = 0
    if row.source_stage_item_id:
        storage_ids = db.execute(
            select(MailStorage.id).where(MailStorage.source_stage_item_id == row.source_stage_item_id)
        ).scalars().all()
        if storage_ids:
            db.execute(delete(MailStorageAttachment).where(MailStorageAttachment.mail_storage_id.in_(storage_ids)))
            db.execute(delete(MailStorage).where(MailStorage.id.in_(storage_ids)))
            mail_storage_deleted = len(storage_ids)

    return {
        "emails_hard_deleted": emails_hard_deleted,
        "mail_links": mail_links,
        "mail_storage_deleted": mail_storage_deleted,
    }


def _requeue_mail_to_classify_after_delete(db: Session, row: DocumentInvoice) -> dict[str, Any]:
    from app.models.mail_to_classify import MailToClassify

    mailbox = str(row.mailbox or "").strip()
    message_id = str(row.message_id_o365 or "").strip()
    if not mailbox or not message_id:
        return {"requeued": False, "reason": "missing_mail_ref"}

    queue_row = db.execute(
        select(MailToClassify).where(
            MailToClassify.mailbox == mailbox,
            MailToClassify.message_id_o365 == message_id,
        )
    ).scalar_one_or_none()
    now = datetime.now(UTC)
    if queue_row is None:
        queue_row = MailToClassify(
            mailbox=mailbox,
            message_id_o365=message_id,
            status="pending",
            last_mailbox_scan_at=now,
        )
        db.add(queue_row)
        created = True
    else:
        queue_row.status = "pending"
        queue_row.stage_item_id = None
        queue_row.last_error = None
        queue_row.last_mailbox_scan_at = now
        created = False
    return {
        "requeued": True,
        "created": created,
        "mailbox": mailbox,
        "message_id_o365": message_id,
    }


def delete_invoice(
    db: Session,
    *,
    invoice_id: UUID,
    mode: str = "db_only",
) -> tuple[DocumentInvoice, dict[str, Any]]:
    row = db.execute(
        select(DocumentInvoice).where(
            DocumentInvoice.id == invoice_id,
            DocumentInvoice.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if row is None:
        raise ValueError("Invoice metadata not found")

    normalized_mode = str(mode or "db_only").strip().lower()
    if normalized_mode not in {"db_only", "full"}:
        raise ValueError("Unsupported delete mode")

    meta: dict[str, Any] = {
        "mode": normalized_mode,
        "invoice_soft_deleted": False,
        "file_deleted": False,
        "file_skipped_shared": False,
        "file_path": row.file_path,
    }

    if normalized_mode == "full":
        mail_meta = hard_delete_invoice_mail_chain(db, row)
        meta.update(mail_meta)
        meta.update(_requeue_mail_to_classify_after_delete(db, row))

        sharepoint_item_ids: list[str] = []
        if row.document_id:
            doc = db.get(Document, row.document_id)
            if doc and doc.sharepoint_item_id:
                sharepoint_item_ids.append(str(doc.sharepoint_item_id))
        meta["sharepoint_preserved"] = True
        meta["sharepoint_item_ids"] = sharepoint_item_ids

        if row.document_id:
            doc = db.get(Document, row.document_id)
            if doc and doc.deleted_at is None:
                other = db.execute(
                    select(DocumentInvoice.id).where(
                        DocumentInvoice.deleted_at.is_(None),
                        DocumentInvoice.document_id == row.document_id,
                        DocumentInvoice.id != row.id,
                    )
                ).scalar_one_or_none()
                if other is None:
                    doc.deleted_at = datetime.now(UTC)
                    meta["document_soft_deleted"] = str(doc.id)

        resolved = resolve_invoice_file(db, row)
        if resolved.path and resolved.exists:
            refs = count_path_references(db, path=str(resolved.path), exclude_invoice_id=row.id)
            meta["path_references"] = refs
            if refs == 0:
                resolved.path.unlink(missing_ok=True)
                meta["file_deleted"] = True
            else:
                meta["file_skipped_shared"] = True

    row.deleted_at = datetime.now(UTC)
    meta["invoice_soft_deleted"] = True
    # SHALL NOT: delete or null SharePoint archive items — local backup only.
    meta.setdefault("sharepoint_preserved", True)
    db.commit()
    db.refresh(row)
    return row, meta


def soft_delete_invoice(
    db: Session,
    *,
    invoice_id: UUID,
    mode: str = "db_only",
) -> tuple[DocumentInvoice, dict[str, Any]]:
    return delete_invoice(db, invoice_id=invoice_id, mode=mode)


def restore_invoice_row(db: Session, row: DocumentInvoice) -> None:
    row.deleted_at = None


def purge_invoice_and_mail(
    db: Session,
    row: DocumentInvoice,
    *,
    purge_document: bool = True,
) -> dict[str, Any]:
    now = datetime.now(UTC)
    actions: list[str] = []
    mail_links = find_mail_links(db, invoice=row)
    email_ids: set[UUID] = set()
    for link in mail_links:
        att = db.get(DocumentsEmailAttachment, UUID(link["attachment_id"]))
        if att and att.deleted_at is None:
            att.deleted_at = now
            actions.append(f"soft_delete_attachment:{att.id}")
        email_ids.add(UUID(link["email_id"]))

    for email_id in email_ids:
        email = db.get(DocumentsEmail, email_id)
        if email and email.deleted_at is None:
            remaining = db.execute(
                select(DocumentsEmailAttachment.id).where(
                    DocumentsEmailAttachment.email_id == email_id,
                    DocumentsEmailAttachment.deleted_at.is_(None),
                )
            ).scalars().all()
            if not remaining:
                email.deleted_at = now
                actions.append(f"soft_delete_email:{email_id}")

    if purge_document and row.document_id:
        doc = db.get(Document, row.document_id)
        if doc and doc.deleted_at is None:
            other = db.execute(
                select(DocumentInvoice.id).where(
                    DocumentInvoice.deleted_at.is_(None),
                    DocumentInvoice.document_id == row.document_id,
                    DocumentInvoice.id != row.id,
                )
            ).scalar_one_or_none()
            if other is None:
                doc.deleted_at = now
                actions.append(f"soft_delete_document:{doc.id}")

    row.deleted_at = now
    actions.append(f"soft_delete_invoice:{row.id}")
    return {"invoice_id": str(row.id), "actions": actions, "mail_links": mail_links}


def invoice_storage_consistency_extended(
    db: Session,
    *,
    invoices_root: Path,
    legacy_root: Path,
    sample_limit: int = 200,
    verify_hash: bool = False,
) -> dict[str, Any]:
    rows = db.execute(
        select(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None)).order_by(DocumentInvoice.created_at.desc())
    ).scalars().all()
    doc_ids = [row.document_id for row in rows if row.document_id]
    docs_by_id: dict[UUID, Document] = {}
    if doc_ids:
        docs = db.execute(select(Document).where(Document.id.in_(doc_ids), Document.deleted_at.is_(None))).scalars().all()
        docs_by_id = {doc.id: doc for doc in docs}

    referenced_paths: set[str] = set()
    samples: list[dict[str, Any]] = []
    status_counts = {"ok": 0, "missing_file": 0, "path_only_on_document": 0, "no_path": 0, "hash_mismatch": 0}

    for invoice_row in rows:
        doc = docs_by_id.get(invoice_row.document_id) if invoice_row.document_id else None
        resolved = resolve_invoice_file(db, invoice_row, document=doc)
        status = classify_row_status(invoice_row, resolved)
        if verify_hash and resolved.exists and resolved.path and invoice_row.content_hash:
            try:
                if file_hash(resolved.path) != str(invoice_row.content_hash):
                    status = "hash_mismatch"
            except OSError:
                status = "missing_file"
        status_counts[status] = status_counts.get(status, 0) + 1
        path_str = str(resolved.path) if resolved.path else (invoice_row.file_path or (doc.file_path if doc else None))
        if resolved.exists and resolved.path:
            referenced_paths.add(str(resolved.path.resolve()))
        if len(samples) < max(10, min(sample_limit, 500)):
            samples.append(
                {
                    "status": status,
                    "invoice_id": str(invoice_row.id),
                    "document_id": str(invoice_row.document_id) if invoice_row.document_id else None,
                    "invoice_nr": invoice_row.invoice_nr,
                    "file_path": path_str,
                    "resolved_source": resolved.source,
                    "document_file_name": invoice_row.original_filename or (doc.original_filename if doc else None),
                    "content_hash": invoice_row.content_hash,
                    "size_bytes": resolved.size_bytes,
                }
            )

    invoice_files: list[str] = []
    for root in (invoices_root, legacy_root):
        if root.exists():
            for file in root.rglob("*"):
                if file.is_file():
                    invoice_files.append(str(file.resolve()))
    orphan_files = [path for path in invoice_files if path not in referenced_paths]

    return {
        "summary": {
            "rows_checked": len(rows),
            "status_counts": status_counts,
            "referenced_files": len(referenced_paths),
            "scanned_invoice_files": len(invoice_files),
            "orphan_file_count": len(orphan_files),
        },
        "samples": samples[: max(1, min(sample_limit, 500))],
        "orphan_files_sample": orphan_files[:100],
        "roots": {
            "invoices_root": str(invoices_root),
            "legacy_root": str(legacy_root),
        },
    }


def audit_documents_file_paths(db: Session, *, limit: int = 5000) -> dict[str, Any]:
    rows = db.execute(
        select(Document).where(Document.deleted_at.is_(None)).order_by(Document.created_at.desc()).limit(limit)
    ).scalars().all()
    updated_needed: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    ok = 0
    for row in rows:
        path_str = str(row.file_path or "").strip()
        if not path_str:
            missing.append({"document_id": str(row.id), "reason": "empty_file_path"})
            continue
        path = Path(path_str)
        if not path.is_file():
            missing.append({"document_id": str(row.id), "file_path": path_str, "reason": "missing_on_disk"})
            continue
        ok += 1
        if not row.new_filename:
            updated_needed.append({"document_id": str(row.id), "file_path": path_str, "suggested_new_filename": path.name})

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "summary": {
            "rows_checked": len(rows),
            "ok": ok,
            "missing": len(missing),
            "needs_new_filename": len(updated_needed),
        },
        "missing": missing[:500],
        "needs_new_filename": updated_needed[:500],
    }


def collect_referenced_invoice_paths(db: Session) -> set[str]:
    referenced: set[str] = set()
    rows = db.execute(
        select(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None))
    ).scalars().all()
    doc_ids = [row.document_id for row in rows if row.document_id]
    docs_by_id: dict[UUID, Document] = {}
    if doc_ids:
        docs = db.execute(select(Document).where(Document.id.in_(doc_ids), Document.deleted_at.is_(None))).scalars().all()
        docs_by_id = {doc.id: doc for doc in docs}
    for row in rows:
        doc = docs_by_id.get(row.document_id) if row.document_id else None
        resolved = resolve_invoice_file(db, row, document=doc)
        if resolved.exists and resolved.path:
            referenced.add(str(resolved.path.resolve()))
        elif row.file_path:
            path = Path(str(row.file_path))
            if path.is_file():
                referenced.add(str(path.resolve()))
    return referenced


def scan_rechnungseingang_orphans(referenced_paths: set[str]) -> list[str]:
    root = storage_roots()["rechnungseingang"]
    if not root.exists():
        return []
    orphans: list[str] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
            continue
        resolved = str(path.resolve())
        if resolved not in referenced_paths:
            orphans.append(resolved)
    return orphans


def scan_committed_document_orphans(referenced_paths: set[str]) -> list[str]:
    root = storage_roots()["committed_documents"]
    if not root.exists():
        return []
    orphans: list[str] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
            continue
        resolved = str(path.resolve())
        if resolved not in referenced_paths:
            orphans.append(resolved)
    return orphans


def cleanup_rechnungseingang_orphans(db: Session, *, apply: bool = False) -> dict[str, Any]:
    referenced = collect_referenced_invoice_paths(db)
    orphans = scan_rechnungseingang_orphans(referenced)
    committed_orphans = scan_committed_document_orphans(referenced)
    deleted: list[str] = []
    errors: list[dict[str, str]] = []
    if apply:
        for path_str in orphans:
            try:
                Path(path_str).unlink(missing_ok=True)
                deleted.append(path_str)
            except OSError as exc:
                errors.append({"path": path_str, "error": str(exc)})
    return {
        "apply": apply,
        "referenced_paths": len(referenced),
        "rechnungseingang_orphans": orphans,
        "rechnungseingang_orphan_count": len(orphans),
        "deleted": deleted,
        "delete_errors": errors,
        "committed_orphans_report_only": committed_orphans[:500],
        "committed_orphan_count": len(committed_orphans),
    }


def apply_email_crossref_from_links(db: Session, row: DocumentInvoice) -> dict[str, Any]:
    links = find_mail_links(db, invoice=row)
    if not links:
        return {"status": "no_mail_link", "mail_links": []}
    primary = links[0]
    email_id = UUID(str(primary["email_id"]))
    email = db.get(DocumentsEmail, email_id)
    if email is None:
        return {"status": "email_not_found", "mail_links": links}
    changed: list[str] = []
    if row.source_email_id != email.id:
        row.source_email_id = email.id
        changed.append("source_email_id")
    mailbox = str(email.mailbox or primary.get("mailbox") or "").strip() or None
    if row.mailbox != mailbox:
        row.mailbox = mailbox
        changed.append("mailbox")
    message_id = str(email.message_id_o365 or primary.get("message_id_o365") or "").strip() or None
    if row.message_id_o365 != message_id:
        row.message_id_o365 = message_id
        changed.append("message_id_o365")
    return {
        "status": "updated" if changed else "already_ok",
        "changed_fields": changed,
        "mail_links": links,
        "email_id": str(email.id),
    }


def clear_zombie_source_stage_item_ids(db: Session) -> dict[str, Any]:
    from app.models.mail_stage import MailStageItem

    rows = db.execute(
        select(DocumentInvoice).where(
            DocumentInvoice.deleted_at.is_(None),
            DocumentInvoice.source_stage_item_id.is_not(None),
        )
    ).scalars().all()
    cleared: list[dict[str, str]] = []
    kept: list[dict[str, str]] = []
    for row in rows:
        stage_id = row.source_stage_item_id
        if stage_id is None:
            continue
        stage_exists = db.get(MailStageItem, stage_id) is not None
        row.source_stage_item_id = None
        entry = {
            "invoice_id": str(row.id),
            "previous_stage_item_id": str(stage_id),
            "stage_row_existed": stage_exists,
        }
        cleared.append(entry)
    return {
        "cleared_count": len(cleared),
        "kept_count": len(kept),
        "cleared": cleared,
        "kept": kept,
    }


def verify_rechnungsliste_gates(db: Session) -> dict[str, Any]:
    from app.models.mail_stage import MailStageItem

    rows = db.execute(
        select(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None))
    ).scalars().all()
    doc_ids = [row.document_id for row in rows if row.document_id]
    docs_by_id: dict[UUID, Document] = {}
    if doc_ids:
        docs = db.execute(select(Document).where(Document.id.in_(doc_ids), Document.deleted_at.is_(None))).scalars().all()
        docs_by_id = {doc.id: doc for doc in docs}

    g1_missing: list[dict[str, Any]] = []
    g2_missing: list[dict[str, Any]] = []
    g3_zombies: list[dict[str, Any]] = []
    for row in rows:
        doc = docs_by_id.get(row.document_id) if row.document_id else None
        resolved = resolve_invoice_file(db, row, document=doc)
        if not resolved.exists:
            g1_missing.append(
                {
                    "invoice_id": str(row.id),
                    "invoice_nr": row.invoice_nr,
                    "file_path": row.file_path,
                    "resolved_source": resolved.source,
                }
            )
        if not row.source_email_id:
            g2_missing.append(
                {
                    "invoice_id": str(row.id),
                    "invoice_nr": row.invoice_nr,
                    "mail_links": find_mail_links(db, invoice=row),
                }
            )
        if row.source_stage_item_id:
            stage = db.get(MailStageItem, row.source_stage_item_id)
            if stage is None:
                g3_zombies.append(
                    {
                        "invoice_id": str(row.id),
                        "source_stage_item_id": str(row.source_stage_item_id),
                    }
                )

    referenced = collect_referenced_invoice_paths(db)
    rechnung_orphans = scan_rechnungseingang_orphans(referenced)
    committed_orphans = scan_committed_document_orphans(referenced)

    gates = {
        "G1_file_exists": {
            "pass": len(g1_missing) == 0,
            "total": len(rows),
            "ok": len(rows) - len(g1_missing),
            "failures": g1_missing,
        },
        "G2_source_email_id": {
            "pass": len(g2_missing) == 0,
            "total": len(rows),
            "ok": len(rows) - len(g2_missing),
            "failures": g2_missing,
        },
        "G3_no_zombie_stage_item_id": {
            "pass": len(g3_zombies) == 0,
            "failures": g3_zombies,
        },
        "G4_rechnungseingang_orphans": {
            "pass": len(rechnung_orphans) == 0,
            "orphan_count": len(rechnung_orphans),
            "orphans_sample": rechnung_orphans[:50],
        },
        "G5_committed_orphans_report": {
            "orphan_count": len(committed_orphans),
            "orphans_sample": committed_orphans[:50],
        },
    }
    all_pass = gates["G1_file_exists"]["pass"] and gates["G2_source_email_id"]["pass"] and gates["G3_no_zombie_stage_item_id"]["pass"] and gates["G4_rechnungseingang_orphans"]["pass"]
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "all_gates_pass": all_pass,
        "gates": gates,
        "summary": {
            "active_invoices": len(rows),
            "strict_resolver": not file_resolver.ALLOW_LEGACY_INVOICE_RESOLVE,
        },
    }


def verify_committed_stage_empty(db: Session, *, message_id_o365: str) -> dict[str, Any]:
    from app.models.mail_stage import MailStageAttachment, MailStageItem

    msg = str(message_id_o365 or "").strip()
    stage_items = db.execute(
        select(MailStageItem.id).where(MailStageItem.message_id == msg)
    ).scalars().all()
    attachments = []
    if stage_items:
        attachments = db.execute(
            select(MailStageAttachment.id).where(MailStageAttachment.mail_stage_item_id.in_(stage_items))
        ).scalars().all()
    return {
        "message_id_o365": msg,
        "stage_items_remaining": len(stage_items),
        "stage_attachments_remaining": len(attachments),
        "pass": len(stage_items) == 0 and len(attachments) == 0,
    }


def backfill_document_new_filenames(db: Session, row: Document) -> bool:
    path_str = str(row.file_path or "").strip()
    if not path_str or row.new_filename:
        return False
    row.new_filename = Path(path_str).name
    return True
