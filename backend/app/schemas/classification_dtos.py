"""Classification DTOs split per concern (mailstage-master-konsolidiert).

These DTOs separate four concerns that previously lived in flat dictionaries:
    - :class:`EmailClassificationDTO`      mail-level meta (subject, sender, ...)
    - :class:`DocumentClassificationDTO`   per-attachment doc-type + bool nodes
    - :class:`InvoiceClassificationDTO`    invoice-specific extracted fields
    - :class:`CertificateClassificationDTO`  subscheine/A1/certificates fields

Each DTO is a Pydantic model and is intended to be:
    * persistence-shape neutral (no SQLAlchemy types)
    * stable over wire (frontend api.js consumer)
    * additive (extra fields ignored or carried in ``extra_fields``)
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore", arbitrary_types_allowed=True)


class BoolDecisionNodeDTO(_Base):
    name: str
    value: bool
    reason_code: str
    confidence: float = 0.0
    detail: Optional[str] = None


class EmailClassificationDTO(_Base):
    """Mail-level classification metadata for one MailStageItem."""

    item_id: str
    mailbox: str
    message_id: str
    subject: Optional[str] = None
    sender_email: Optional[str] = None
    sender_name: Optional[str] = None
    received_at: Optional[datetime] = None
    classification_type: Optional[str] = None
    classification_label_de: Optional[str] = None
    entity_kind: Optional[str] = None
    prematch_entity_id: Optional[str] = None
    prematch_label: Optional[str] = None
    prematch_reason: Optional[str] = None
    matching_status: Optional[str] = None
    matching_score: Optional[float] = None
    processing_state: Optional[str] = None
    source_folder_id: Optional[str] = None
    source_folder_name: Optional[str] = None
    source_folder_path: Optional[str] = None
    direction: Optional[str] = None
    is_ready_for_stage_list: bool = False
    stage_processing_status: Optional[str] = None
    stage_ready_reason_codes: list[str] = Field(default_factory=list)
    nodes: list[BoolDecisionNodeDTO] = Field(default_factory=list)


class DocumentClassificationDTO(_Base):
    """Per-attachment classification result (doc-type module decision)."""

    attachment_id: str
    item_id: str
    doc_type_code: str
    doc_type_label_de: Optional[str] = None
    storage_data_table: Optional[str] = None
    mime_type: Optional[str] = None
    attachment_name: Optional[str] = None
    text_is_empty: bool = False
    ocr_status: str = "queued"
    accepted_fields: dict[str, Any] = Field(default_factory=dict)
    rejected_fields: dict[str, Any] = Field(default_factory=dict)
    rejection_reasons: dict[str, list[str]] = Field(default_factory=dict)
    blocking_reasons: list[str] = Field(default_factory=list)
    validation_flags: list[str] = Field(default_factory=list)
    required_missing: list[str] = Field(default_factory=list)
    nodes: list[BoolDecisionNodeDTO] = Field(default_factory=list)
    llm_used: bool = False
    llm_revalidated: bool = False


class InvoiceClassificationDTO(_Base):
    """Invoice-specific fields routed to ``documents_invoices``."""

    attachment_id: str
    item_id: str
    invoice_nr: Optional[str] = None
    invoice_date: Optional[date] = None
    invoice_date_source: Optional[str] = None
    invoice_date_confidence: Optional[float] = None
    invoice_date_ambiguous: Optional[bool] = None
    value_net_euro: Optional[float] = None
    value_vat_euro: Optional[float] = None
    value_vat_percent: Optional[float] = None
    value_gross_euro: Optional[float] = None
    currency: Optional[str] = None
    tax_exchange: Optional[str] = None
    tax_id: Optional[str] = None
    sender_company: Optional[str] = None
    sender_country: Optional[str] = None
    recipient_company: Optional[str] = None
    recipient_country: Optional[str] = None
    storage_data_table: str = "documents_invoices"
    finalize_contract_complete: bool = False
    is_correction: Optional[bool] = None
    duplicate_group_id: Optional[str] = None
    resolution_role: Optional[str] = None
    resolution_score: Optional[float] = None
    resolution_reasons: list[str] = Field(default_factory=list)
    invoice_correct: Optional[bool] = None
    invoice_correct_reasons: list[str] = Field(default_factory=list)


class CertificateClassificationDTO(_Base):
    """Subscheine / Passes / A1 / tax / insurance certificate fields."""

    attachment_id: str
    item_id: str
    cert_type: Optional[str] = None
    cert_reference_no: Optional[str] = None
    valid_from: Optional[date] = None
    valid_until: Optional[date] = None
    is_replacement_of_existing: bool = False
    replaced_document_id: Optional[str] = None
    storage_data_table: Optional[str] = None


class ClassificationBundleDTO(_Base):
    """Composite DTO returned for one MailStageItem in the new contract."""

    email: EmailClassificationDTO
    documents: list[DocumentClassificationDTO] = Field(default_factory=list)
    invoices: list[InvoiceClassificationDTO] = Field(default_factory=list)
    certificates: list[CertificateClassificationDTO] = Field(default_factory=list)


__all__ = [
    "BoolDecisionNodeDTO",
    "EmailClassificationDTO",
    "DocumentClassificationDTO",
    "InvoiceClassificationDTO",
    "CertificateClassificationDTO",
    "ClassificationBundleDTO",
]
