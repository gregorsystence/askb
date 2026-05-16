"""Schemas for Mail Stage-1 import APIs."""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


ALLOWED_CLASSIFICATION_TYPES = {
    "stundenzettel_subunternehmer",
    "stundenabrechnung_kunde",
    "eingangsrechnung_subunternehmer",
    "eingangsrechnung_lieferant",
    "mahnungseingang",
    "bestellung_kunde",
    "scheine_subunternehmer",
    "sonstiges",
}

ALLOWED_ENTITY_KINDS = {"subunternehmer", "kunde", "lieferant", "unknown"}


class EmailStagePreflightResponse(BaseModel):
    ok: bool
    mailbox: str
    detail: str


class EmailStageScanRequest(BaseModel):
    top: int = Field(default=100, ge=1, le=200)
    folder: str = Field(default="inbox", max_length=128)
    mode: str = Field(default="full", max_length=24)


class EmailStageAttachmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    mail_stage_item_id: UUID
    attachment_name: str
    mime_type: str | None = None
    size_bytes: int | None = None
    file_hash: str
    storage_path: str
    ocr_status: str
    text_is_empty: bool
    extracted_features: dict | None = None
    extracted_classification: str | None = None
    existing_document_id: str | None = None
    is_duplicate: bool
    created_at: datetime
    updated_at: datetime


class EmailStageItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    run_id: UUID | None = None
    id: UUID
    mailbox: str
    message_id: str
    internet_message_id: str | None = None
    source_folder_id: str | None = None
    source_folder_name: str | None = None
    source_folder_path: str | None = None
    graph_parent_folder_id: str | None = None
    subject: str | None = None
    sender_name: str | None = None
    sender_email: str | None = None
    received_at: str | None = None
    sent_at: str | None = None
    body_preview: str | None = None
    signature_text: str | None = None
    classification_type: str
    entity_kind: str
    prematch_entity_id: str | None = None
    prematch_label: str | None = None
    prematch_confidence: float | None = None
    prematch_reason: str | None = None
    matching_status: str
    matching_score: float | None = None
    matching_quality: str | None = None
    matching_reasons: dict | None = None
    has_attachments: bool
    attachment_count: int
    processing_state: str
    committed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class EmailStageScanResponse(BaseModel):
    scanned: int
    inserted: int
    skipped_existing_messages: int
    mailbox: str


class EmailStageRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    mailbox: str
    status: str
    mode: str
    next_link: str | None = None
    current_folder_id: str | None = None
    current_folder_name: str | None = None
    total_folders: int
    processed_folders: int
    total_messages_seen: int
    total_messages_with_attachments: int
    total_inserted: int
    total_already_present: int
    total_failed: int
    last_message_received_at: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    last_error: str | None = None
    created_at: datetime
    updated_at: datetime


class EmailStageRunStartRequest(BaseModel):
    top: int = Field(default=100, ge=1, le=200)
    mode: str = Field(default="full", max_length=24)


class EmailStageReconciliationResponse(BaseModel):
    mailbox: str
    graph_total_messages: int
    graph_messages_with_attachments: int
    stage_total_items: int
    stage_total_attachments: int
    missing_messages_with_attachments: int
    duplicate_stage_attachments: int
    scope_folder_ids: list[str] = Field(default_factory=list)
    scope_folder_paths: list[str] = Field(default_factory=list)


class EmailStageListResponse(BaseModel):
    total: int
    items: list[EmailStageItemRead]


class EmailStageItemPatchRequest(BaseModel):
    classification_type: str | None = None
    entity_kind: str | None = None
    prematch_entity_id: str | None = Field(default=None, max_length=64)
    prematch_label: str | None = Field(default=None, max_length=255)
    prematch_confidence: float | None = None
    prematch_reason: str | None = None
    matching_status: str | None = Field(default=None, max_length=32)


class EmailStageResearchEntityHit(BaseModel):
    entity_id: str
    label: str
    confidence: float
    reason: str


class EmailStageResearchDocumentHit(BaseModel):
    attachment_id: str
    attachment_name: str
    file_hash: str
    existing_document_id: str | None = None
    confidence: float
    reason: str


class EmailStageResearchBucket(BaseModel):
    subunternehmer: list[EmailStageResearchEntityHit] = Field(default_factory=list)
    kunde: list[EmailStageResearchEntityHit] = Field(default_factory=list)
    kundenkontakt: list[EmailStageResearchEntityHit] = Field(default_factory=list)
    lieferant: list[EmailStageResearchEntityHit] = Field(default_factory=list)
    documents_by_hash: list[EmailStageResearchDocumentHit] = Field(default_factory=list)


class EmailStageResearchResponse(BaseModel):
    item_id: str
    best: EmailStageResearchBucket
    alternatives: EmailStageResearchBucket


class EmailStageActionRequest(BaseModel):
    action_type: str = Field(max_length=64)
    payload: dict = Field(default_factory=dict)


class EmailStageActionEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    mail_stage_item_id: UUID
    action_type: str
    result_status: str
    message: str | None = None
    payload: dict | None = None
    created_at: datetime
    updated_at: datetime


class EmailStageActionResponse(BaseModel):
    ok: bool
    item: EmailStageItemRead
    event: EmailStageActionEventRead


class EmailStageBatchCommitRequest(BaseModel):
    item_ids: list[UUID] = Field(default_factory=list)
    batch_size: int = Field(default=50, ge=1, le=200)
    only_ready: bool = True


class EmailStageBatchCommitChunkResult(BaseModel):
    batch_index: int
    requested: int
    processed: int
    failed: int
    failed_item_ids: list[str] = Field(default_factory=list)


class EmailStageBatchCommitResponse(BaseModel):
    ok: bool
    total_requested: int
    total_processed: int
    total_failed: int
    remaining: int
    chunks: list[EmailStageBatchCommitChunkResult] = Field(default_factory=list)


class EmailStageAttachmentRepairRequest(BaseModel):
    limit: int = Field(default=200, ge=1, le=2000)


class EmailStageAttachmentRepairResponse(BaseModel):
    ok: bool
    checked: int
    repaired: int
    failed_items: int
    failed_attachment_downloads: int
    failed_item_ids: list[str] = Field(default_factory=list)


class EmailStageCronStateRead(BaseModel):
    mailbox: str
    cron_enabled: bool
    cron_interval_minutes: int
    next_run_at: datetime | None = None
    last_seen_received_at: str | None = None
    last_run_started_at: datetime | None = None
    last_run_finished_at: datetime | None = None
    last_run_status: str | None = None
    last_run_error: str | None = None


class EmailStageCronStatePatchRequest(BaseModel):
    cron_enabled: bool | None = None
    cron_interval_minutes: int | None = Field(default=None, ge=1, le=1440)
    next_run_at: datetime | None = None


class EmailStageKpiResponse(BaseModel):
    total_open: int
    total_committed: int
    total_discarded: int
    sonstiges_count: int
    auto_match_rate: float
    review_rate: float
