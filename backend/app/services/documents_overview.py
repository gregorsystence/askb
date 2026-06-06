"""Unified read-only document overview across file-backed documents and invoices."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.contractor import Contractor
from app.models.customer import Customer
from app.models.document import Document, DocumentType
from app.models.document_contract import DocumentContract
from app.models.document_invoice import DocumentInvoice
from app.models.document_order import DocumentOrder
from app.models.supplier import Supplier
from app.services import document_file_resolver as file_resolver
from app.services import document_invoices
from app.services.document_scheine_paths import classify_document_file_status


def _normalize_q(value: str | None) -> str:
    return str(value or "").strip().lower()


def _normalize_owner_kind(value: str | None) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "none"
    if "." in raw:
        raw = raw.rsplit(".", 1)[-1]
    return raw.lower()


def _entity_kind_for_document_type(code: str | None) -> str:
    normalized = str(code or "").strip().lower()
    if normalized == "bank_statement":
        return "bank_statement"
    if normalized in {
        "a1",
        "first_aid_certificate",
        "insurance",
        "forklift_license",
        "lift_platform_license",
        "welder_pass",
        "tax_certificate",
        "other_proof",
        "subschein",
    }:
        return "schein"
    return "document"


def _invoice_direction_label(invoice_type: str | None) -> str | None:
    normalized = str(invoice_type or "").strip().lower()
    if normalized == "incoming":
        return "Eingang"
    if normalized == "outgoing":
        return "Ausgang"
    return None


def _file_status_bucket(status: str | None) -> str:
    normalized = str(status or "").strip().lower()
    if normalized in {"ok", "ok_fallback"}:
        return "ok"
    if normalized in {"missing_file", "no_path"}:
        return "missing"
    return normalized or "unknown"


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


def _owner_kind_label(kind: str | None) -> str:
    labels = {
        "contractor": "Subunternehmer",
        "customer": "Kunde",
        "supplier": "Lieferant",
        "subunternehmer": "Subunternehmer",
        "lieferant": "Lieferant",
        "kunde": "Kunde",
        "mandant": "Mandant",
        "none": "Ohne Zuordnung",
    }
    normalized = _normalize_owner_kind(kind)
    return labels.get(normalized, normalized or "—")


def _serialize_schein_row(db: Session, doc: Document, dtype: DocumentType) -> dict[str, Any]:
    resolved = file_resolver.resolve_document_file(doc, db=db)
    file_status = classify_document_file_status(doc, resolved)
    owner_kind = _normalize_owner_kind(str(doc.owner_kind.value if hasattr(doc.owner_kind, "value") else doc.owner_kind))
    type_code = str(dtype.code or "")
    return {
        "id": str(doc.id),
        "storage_data_table": "documents",
        "entity_kind": _entity_kind_for_document_type(type_code),
        "display_title": doc.original_filename or doc.reference_no or str(doc.id),
        "original_filename": doc.original_filename,
        "owner_kind": owner_kind,
        "owner_kind_label": _owner_kind_label(owner_kind),
        "owner_id": str(doc.owner_id) if doc.owner_id else None,
        "owner_label": _owner_label(db, owner_kind, doc.owner_id),
        "document_type_id": str(doc.document_type_id),
        "document_type_code": type_code,
        "document_type_label": dtype.label_de or type_code,
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "reference_no": doc.reference_no,
        "file_status": file_status,
        "file_exists": resolved.exists,
        "detail_route": "/dokumente/suscheine" if _entity_kind_for_document_type(type_code) == "schein" else "/dokumente",
        "file_route": f"/documents/{doc.id}/file",
        "ocr_text": doc.ocr_text,
        "translation_text_de": doc.translation_text_de,
    }


def _serialize_invoice_row(db: Session, row: DocumentInvoice) -> dict[str, Any]:
    doc = db.get(Document, row.document_id) if row.document_id else None
    resolved = file_resolver.resolve_invoice_file(db, row, document=doc)
    file_status = file_resolver.classify_invoice_file_status(row, resolved)
    sender_type = _normalize_owner_kind(row.sender_type)
    direction = _invoice_direction_label(row.invoice_type)
    if sender_type == "subunternehmer":
        invoice_type_label = "Subunternehmer-Rechnung"
    elif sender_type == "lieferant":
        invoice_type_label = "Lieferanten-Rechnung"
    else:
        invoice_type_label = "Rechnung"
    return {
        "id": str(row.id),
        "storage_data_table": "documents_invoices",
        "entity_kind": "invoice",
        "display_title": row.invoice_nr or row.original_filename or row.sender_company or str(row.id),
        "original_filename": row.original_filename or (doc.original_filename if doc else None),
        "owner_kind": sender_type,
        "owner_kind_label": _owner_kind_label(sender_type),
        "owner_id": row.sender_reference_id,
        "owner_label": _sender_label(db, sender_type, row.sender_reference_id),
        "document_type_id": None,
        "document_type_code": "subcontractor_invoice" if sender_type == "subunternehmer" else "supplier_invoice",
        "document_type_label": invoice_type_label,
        "invoice_direction": row.invoice_type,
        "invoice_direction_label": direction,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "reference_no": row.invoice_nr,
        "file_status": file_status,
        "file_exists": resolved.exists,
        "detail_route": "/dokumente/rechnungen",
        "file_route": f"/documents-invoices/{row.id}/file",
        "mandant_id": str(row.mandant_id) if row.mandant_id else None,
        "invoice_text_german": row.invoice_text_german,
        "invoices_text_original": row.invoices_text_original,
    }


_CONTRACT_SUBTYPE_LABELS: dict[str, str] = {
    "werkvertrag": "Werkvertrag",
    "rahmenvertrag": "Rahmenvertrag",
    "nda": "NDA",
    "contract_amendment": "Nachtrag",
    "ehs_terms": "EHS-Bedingungen",
    "equipmentliste": "Equipmentliste",
    "agb_subcontractor": "AGB SU",
    "workpackage": "Arbeitspaket",
}


def _contract_file_status(row: DocumentContract) -> str:
    if row.file_path and Path(row.file_path).exists():
        return "ok"
    if row.file_path:
        return "missing"
    return "no_path"


def _order_file_status(row: DocumentOrder) -> str:
    if row.file_path and Path(row.file_path).exists():
        return "ok"
    if row.file_path:
        return "missing"
    return "no_path"


def _serialize_contract_row(db: Session, row: DocumentContract) -> dict[str, Any]:
    subtype = str(row.contract_subtype or "").strip()
    display_title = (
        row.contract_name
        or row.contract_number
        or row.project_number
        or row.original_filename
        or str(row.id)
    )
    sender_type = _normalize_owner_kind(row.sender_type)
    return {
        "id": str(row.id),
        "storage_data_table": "documents_contracts",
        "entity_kind": "contract",
        "display_title": display_title,
        "original_filename": row.original_filename,
        "owner_kind": sender_type,
        "owner_kind_label": _owner_kind_label(sender_type),
        "owner_id": row.sender_reference_id,
        "owner_label": _sender_label(db, sender_type, row.sender_reference_id),
        "document_type_id": None,
        "document_type_code": subtype or "contract",
        "document_type_label": _CONTRACT_SUBTYPE_LABELS.get(subtype, subtype or "Vertrag"),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "reference_no": row.contract_number or row.project_number,
        "file_status": _contract_file_status(row),
        "file_exists": row.file_path is not None and Path(row.file_path).exists(),
        "detail_route": "/kunden/vertraege",
        "file_route": f"/documents-contracts/{row.id}/file",
        "contract_subtype": subtype,
        "contract_number": row.contract_number,
        "project_number": row.project_number,
        "contract_date": row.contract_date.isoformat() if row.contract_date else None,
    }


def _serialize_order_row(db: Session, row: DocumentOrder) -> dict[str, Any]:
    sender_type = _normalize_owner_kind(row.sender_type)
    display_title = (
        getattr(row, "order_number", None)
        or row.original_filename
        or str(row.id)
    )
    return {
        "id": str(row.id),
        "storage_data_table": "documents_orders",
        "entity_kind": "order",
        "display_title": display_title,
        "original_filename": row.original_filename,
        "owner_kind": sender_type,
        "owner_kind_label": _owner_kind_label(sender_type),
        "owner_id": row.sender_reference_id,
        "owner_label": _sender_label(db, sender_type, row.sender_reference_id),
        "document_type_id": None,
        "document_type_code": "purchase_order",
        "document_type_label": "Bestellung",
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "reference_no": getattr(row, "order_number", None),
        "file_status": _order_file_status(row),
        "file_exists": row.file_path is not None and Path(row.file_path).exists(),
        "detail_route": "/dokumente",
        "file_route": f"/documents-orders/{row.id}/file",
        "order_number": getattr(row, "order_number", None),
        "order_date": row.order_date.isoformat() if getattr(row, "order_date", None) else None,
    }


def list_documents_overview(
    db: Session,
    *,
    owner_kind: str | None = None,
    owner_id: UUID | None = None,
    document_type_id: UUID | None = None,
    document_type_code: str | None = None,
    entity_kind: str | None = None,
    file_status: str | None = None,
    q: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    query = _normalize_q(q)
    wanted_owner = _normalize_q(owner_kind)
    wanted_code = _normalize_q(document_type_code)
    wanted_entity = _normalize_q(entity_kind)
    wanted_file_status = _normalize_q(file_status)
    items: list[dict[str, Any]] = []
    # The Document table uses owner_kind values like "contractor"/"customer" while
    # DocumentContract/DocumentOrder use sender_type values like "subunternehmer"/"kunde".
    # Map the filter value so both tables are queried correctly.
    _OWNER_KIND_ALIAS: dict[str, str] = {
        "contractor": "subunternehmer",
        "customer": "kunde",
        "supplier": "lieferant",
    }
    eff_owner = _OWNER_KIND_ALIAS.get(wanted_owner or "", wanted_owner or "")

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

    # Contracts
    if not wanted_entity or wanted_entity == "contract":
        con_stmt = select(DocumentContract).where(DocumentContract.deleted_at.is_(None)).order_by(DocumentContract.created_at.desc())
        if owner_id and eff_owner in {"subunternehmer", "lieferant", "kunde", "mandant"}:
            con_stmt = con_stmt.where(
                DocumentContract.sender_type == eff_owner,
                DocumentContract.sender_reference_id == str(owner_id),
            )
        elif eff_owner and eff_owner not in {"", "all"}:
            con_stmt = con_stmt.where(DocumentContract.sender_type == eff_owner)
        for con_row in db.execute(con_stmt.limit(max(limit * 3, 300))).scalars().all():
            serialized = _serialize_contract_row(db, con_row)
            if _matches_q(
                serialized["display_title"],
                serialized["owner_label"],
                serialized["document_type_label"],
                serialized["reference_no"],
                serialized.get("contract_number"),
                serialized.get("project_number"),
                q=query,
            ):
                items.append(serialized)

    # Orders
    if not wanted_entity or wanted_entity == "order":
        ord_stmt = select(DocumentOrder).where(DocumentOrder.deleted_at.is_(None)).order_by(DocumentOrder.created_at.desc())
        if owner_id and eff_owner in {"subunternehmer", "lieferant", "kunde", "mandant"}:
            ord_stmt = ord_stmt.where(
                DocumentOrder.sender_type == eff_owner,
                DocumentOrder.sender_reference_id == str(owner_id),
            )
        elif eff_owner and eff_owner not in {"", "all"}:
            ord_stmt = ord_stmt.where(DocumentOrder.sender_type == eff_owner)
        for ord_row in db.execute(ord_stmt.limit(max(limit * 3, 300))).scalars().all():
            serialized = _serialize_order_row(db, ord_row)
            if _matches_q(
                serialized["display_title"],
                serialized["owner_label"],
                serialized["document_type_label"],
                serialized["reference_no"],
                q=query,
            ):
                items.append(serialized)

    def _include_row(row: dict[str, Any]) -> bool:
        if wanted_entity and _normalize_q(row.get("entity_kind")) != wanted_entity:
            return False
        if wanted_file_status:
            bucket = _file_status_bucket(str(row.get("file_status") or ""))
            if wanted_file_status == "ok" and bucket != "ok":
                return False
            if wanted_file_status == "missing" and bucket != "missing":
                return False
        return True

    items = [row for row in items if _include_row(row)]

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
