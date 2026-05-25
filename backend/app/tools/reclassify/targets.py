"""Resolve reclassification targets (stage attachment / committed document)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document import Document, DocumentType
from app.models.document_invoice import DocumentInvoice
from app.models.mail_stage import MailStageAttachment, MailStageItem

Scope = Literal["stage-attachment", "committed-document"]


@dataclass(slots=True)
class ReclassifyTarget:
    scope: Scope
    target_id: UUID
    stage_item: MailStageItem | None = None
    stage_attachment: MailStageAttachment | None = None
    document_row: Document | None = None
    invoice_row: DocumentInvoice | None = None
    content_hash: str | None = None
    file_path: str | None = None
    filename: str | None = None
    mime_type: str | None = None
    text_original: str | None = None
    text_german: str | None = None
    sender_email: str | None = None
    sender_name: str | None = None
    subject: str | None = None
    body_preview: str | None = None
    attachment_names: list[str] | None = None
    current_document_type_code: str | None = None

    def resolve_document_type_id(self, db: Session, code: str) -> UUID | None:
        row = db.execute(
            select(DocumentType.id).where(DocumentType.code == str(code).strip()).limit(1)
        ).scalar_one_or_none()
        return row


def load_reclassify_target(db: Session, *, scope: Scope, target_id: UUID) -> ReclassifyTarget:
    if scope == "stage-attachment":
        att = db.get(MailStageAttachment, target_id)
        if att is None or att.deleted_at is not None:
            raise ValueError("stage_attachment_not_found")
        item = db.get(MailStageItem, att.mail_stage_item_id)
        if item is None or item.deleted_at is not None:
            raise ValueError("stage_item_not_found")
        features = dict(att.extracted_features or {})
        return ReclassifyTarget(
            scope=scope,
            target_id=target_id,
            stage_item=item,
            stage_attachment=att,
            content_hash=str(att.file_hash or "").strip() or None,
            file_path=str(att.storage_path or "").strip() or None,
            filename=att.attachment_name,
            mime_type=att.mime_type,
            text_original=str(features.get("invoices_text_original") or att.ocr_text or "").strip() or None,
            text_german=str(features.get("invoice_text_german") or features.get("translation_text_de") or "").strip() or None,
            sender_email=item.sender_email,
            sender_name=item.sender_name,
            subject=item.subject,
            body_preview=item.body_preview,
            attachment_names=[str(att.attachment_name or "")],
            current_document_type_code=item.classification_type,
        )

    document = db.get(Document, target_id)
    if document is not None and document.deleted_at is None:
        doc_type = db.get(DocumentType, document.document_type_id)
        return ReclassifyTarget(
            scope=scope,
            target_id=target_id,
            document_row=document,
            content_hash=str(document.content_hash or "").strip() or None,
            file_path=str(document.file_path or "").strip() or None,
            filename=document.original_filename,
            mime_type=document.mime_type,
            text_original=str(document.ocr_text or "").strip() or None,
            text_german=str(document.translation_text_de or "").strip() or None,
            attachment_names=[str(document.original_filename or "")],
            current_document_type_code=str(getattr(doc_type.code, "value", doc_type.code) if doc_type else "") or None,
        )

    invoice = db.get(DocumentInvoice, target_id)
    if invoice is not None and invoice.deleted_at is not None:
        invoice = None
    if invoice is not None:
        document = db.get(Document, invoice.document_id) if invoice.document_id else None
        if document is not None and document.deleted_at is not None:
            document = None
        file_path = str(invoice.file_path or "").strip() or (str(document.file_path or "") if document else "")
        return ReclassifyTarget(
            scope=scope,
            target_id=target_id,
            document_row=document,
            invoice_row=invoice,
            content_hash=str(invoice.content_hash or document.content_hash if document else "").strip() or None,
            file_path=file_path or None,
            filename=invoice.original_filename or (document.original_filename if document else None),
            mime_type=invoice.mime_type or (document.mime_type if document else None),
            text_original=str(invoice.invoices_text_original or (document.ocr_text if document else "") or "").strip() or None,
            text_german=str(invoice.invoice_text_german or (document.translation_text_de if document else "") or "").strip() or None,
            sender_email=str(getattr(invoice, "sender_email", None) or "").strip() or None,
            sender_name=str(
                getattr(invoice, "sender_name", None) or getattr(invoice, "sender_company", None) or ""
            ).strip()
            or None,
            attachment_names=[str(invoice.original_filename or "")],
            current_document_type_code="supplier_invoice",
        )

    raise ValueError("committed_target_not_found")
