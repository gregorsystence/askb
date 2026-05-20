"""Unified read-only document overview across documents, invoices, and emails."""
from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.contractor import Contractor
from app.models.customer import Customer
from app.models.document import Document, DocumentType
from app.models.document_invoice import DocumentInvoice
from app.models.documents_email import DocumentsEmail
from app.models.supplier import Supplier
from app.services import document_file_resolver as file_resolver
from app.services import document_invoices
from app.services.document_scheine_paths import classify_document_file_status


def _normalize_q(value: str | None) -> str:
    return str(value or "").strip().lower()


def _owner_label(db: Session, owner_kind: str | None, owner_id: UUID | None) -> str | None:
    if not owner_id:
        return None
    kind = str(owner_kind or "").strip().lower()
    if kind == "contractor":
        row = db.get(Contractor, owner_id)
        if row:
            return f"{row.contractor_name} {row.contractor_first_name or ''}".strip()
    elif kind == "customer":
        row = db.get(Customer, owner_id)
        if row:
            return row.company_name
    elif kind == "supplier":
        row = db.get(Supplier, owner_id)
        if row:
            return row.name or row.company
    return str(owner_id)


def _sender_label(db: Session, sender_type: str | None, sender_reference_id: str | None) -> str | None:
    ref = str(sender_reference_id or "").strip()
    if not ref:
        return None
    try:
        ref_uuid = UUID(ref)
    except ValueError:
        return ref
    kind = str(sender_type or "").strip().lower()
    if kind == "subunternehmer":
        row = db.get(Contractor, ref_uuid)
        if row:
            return f"{row.contractor_name} {row.contractor_first_name or ''}".strip()
    elif kind == "kunde":
        row = db.get(Customer, ref_uuid)
        if row:
            return row.company_name
    elif kind == "lieferant":
        row = db.get(Supplier, ref_uuid)
        if row:
            return row.name or row.company
    return ref


def _matches_q(*parts: str | None, q: str) -> bool:
    if not q:
        return True
    haystack = " ".join(str(part or "") for part in parts).lower()
    return q in haystack


def _serialize_schein_row(db: Session, doc: Document, dtype: DocumentType) -> dict[str, Any]:
    resolved = file_resolver.resolve_document_file(doc, db=db)
    file_status = classify_document_file_status(doc, resolved)
    owner_kind = str(doc.owner_kind or "none")
    return {
        "id": str(doc.id),
        "storage_data_table": "documents",
        "entity_kind": "schein",
        "display_title": doc.original_filename or doc.reference_no or str(doc.id),
        "owner_kind": owner_kind,
        "owner_id": str(doc.owner_id) if doc.owner_id else None,
        "owner_label": _owner_label(db, owner_kind, doc.owner_id),
        "document_type_id": str(doc.document_type_id),
        "document_type_code": dtype.code,
        "document_type_label": dtype.label_de or dtype.code,
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "reference_no": doc.reference_no,
        "file_status": file_status,
        "file_exists": resolved.exists,
        "detail_route": "/dokumente/suscheine",
        "file_route": f"/documents/{doc.id}/file",
    }


def _serialize_invoice_row(db: Session, row: DocumentInvoice) -> dict[str, Any]:
    doc = db.get(Document, row.document_id) if row.document_id else None
    resolved = file_resolver.resolve_invoice_file(db, row, document=doc)
    file_status = file_resolver.classify_invoice_file_status(row, resolved)
    sender_type = str(row.sender_type or "none")
    return {
        "id": str(row.id),
        "storage_data_table": "documents_invoices",
        "entity_kind": "invoice",
        "display_title": row.invoice_nr or row.original_filename or row.sender_company or str(row.id),
        "owner_kind": sender_type,
        "owner_id": row.sender_reference_id,
        "owner_label": _sender_label(db, sender_type, row.sender_reference_id),
        "document_type_id": None,
        "document_type_code": row.invoice_type,
        "document_type_label": row.invoice_type or "Rechnung",
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "reference_no": row.invoice_nr,
        "file_status": file_status,
        "file_exists": resolved.exists,
        "detail_route": "/dokumente/rechnungen",
        "file_route": f"/documents-invoices/{row.id}/file",
        "mandant_id": str(row.mandant_id) if row.mandant_id else None,
    }


def _serialize_email_row(row: DocumentsEmail) -> dict[str, Any]:
    entity_kind = str(row.entity_kind or "none")
    return {
        "id": str(row.id),
        "storage_data_table": "documents_email",
        "entity_kind": "email",
        "display_title": row.subject or row.sender_email or str(row.id),
        "owner_kind": entity_kind,
        "owner_id": str(row.mandant_id) if row.mandant_id else None,
        "owner_label": row.sender_name or row.sender_email,
        "document_type_id": None,
        "document_type_code": row.classification_type,
        "document_type_label": row.classification_type or "E-Mail",
        "created_at": (row.message_date or row.created_at).isoformat() if (row.message_date or row.created_at) else None,
        "reference_no": row.message_id_o365,
        "file_status": "no_path" if not row.has_attachments else "email",
        "file_exists": False,
        "detail_route": "/mailbox",
        "file_route": None,
        "mandant_id": str(row.mandant_id) if row.mandant_id else None,
    }


def list_documents_overview(
    db: Session,
    *,
    owner_kind: str | None = None,
    owner_id: UUID | None = None,
    document_type_id: UUID | None = None,
    document_type_code: str | None = None,
    q: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    query = _normalize_q(q)
    wanted_owner = _normalize_q(owner_kind)
    wanted_code = _normalize_q(document_type_code)
    items: list[dict[str, Any]] = []

    doc_stmt = (
        select(Document, DocumentType)
        .join(DocumentType, DocumentType.id == Document.document_type_id)
        .where(Document.deleted_at.is_(None), DocumentType.deleted_at.is_(None))
        .order_by(Document.created_at.desc())
    )
    if document_type_id:
        doc_stmt = doc_stmt.where(Document.document_type_id == document_type_id)
    if wanted_code:
        doc_stmt = doc_stmt.where(DocumentType.code == document_type_code)
    if owner_id:
        doc_stmt = doc_stmt.where(Document.owner_id == owner_id)
    if wanted_owner and wanted_owner != "all":
        doc_stmt = doc_stmt.where(Document.owner_kind == wanted_owner)
    for doc, dtype in db.execute(doc_stmt.limit(max(limit * 3, 300))).all():
        row = _serialize_schein_row(db, doc, dtype)
        if _matches_q(
            row["display_title"],
            row["owner_label"],
            row["document_type_label"],
            row["reference_no"],
            doc.ocr_text,
            q=query,
        ):
            items.append(row)

    inv_stmt = select(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None)).order_by(DocumentInvoice.created_at.desc())
    if owner_id and wanted_owner in {"subunternehmer", "lieferant", "kunde", "mandant"}:
        inv_stmt = inv_stmt.where(
            DocumentInvoice.sender_type == wanted_owner,
            DocumentInvoice.sender_reference_id == str(owner_id),
        )
    elif wanted_owner and wanted_owner not in {"", "all"}:
        inv_stmt = inv_stmt.where(DocumentInvoice.sender_type == wanted_owner)
    for row in db.execute(inv_stmt.limit(max(limit * 3, 300))).scalars().all():
        serialized = _serialize_invoice_row(db, row)
        if document_type_id or wanted_code:
            code = _normalize_q(serialized.get("document_type_code"))
            if wanted_code and code != wanted_code:
                continue
        if _matches_q(
            serialized["display_title"],
            serialized["owner_label"],
            serialized["document_type_label"],
            serialized["reference_no"],
            row.invoice_text_german,
            row.invoices_text_original,
            q=query,
        ):
            items.append(serialized)

    email_stmt = select(DocumentsEmail).where(DocumentsEmail.deleted_at.is_(None)).order_by(DocumentsEmail.created_at.desc())
    if owner_id:
        email_stmt = email_stmt.where(DocumentsEmail.mandant_id == owner_id)
    if wanted_owner and wanted_owner not in {"", "all"}:
        email_stmt = email_stmt.where(DocumentsEmail.entity_kind == wanted_owner)
    for row in db.execute(email_stmt.limit(max(limit * 3, 300))).scalars().all():
        serialized = _serialize_email_row(row)
        if document_type_id:
            continue
        if wanted_code and _normalize_q(serialized.get("document_type_code")) != wanted_code:
            continue
        if _matches_q(
            serialized["display_title"],
            serialized["owner_label"],
            serialized["document_type_label"],
            row.body_text,
            q=query,
        ):
            items.append(serialized)

    def sort_key(item: dict[str, Any]) -> datetime:
        raw = item.get("created_at")
        if not raw:
            return datetime.min
        try:
            return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            return datetime.min

    items.sort(key=sort_key, reverse=True)
    page = items[offset : offset + limit]
    return {
        "items": page,
        "total": len(items),
        "limit": limit,
        "offset": offset,
    }
