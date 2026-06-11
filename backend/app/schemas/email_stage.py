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

ALLOWED_ENTITY_KINDS = {"subunternehmer", "subunternehmerkontakt", "kunde", "kundenkontakt", "mandant", "lieferant", "lieferantenkontakt", "unknown"}
ALLOWED_STAGE_PROCESSING_STATES = {"staged", "discarded", "needs_review", "error", "committed"}
ALLOWED_STAGE_STATUS_LABELS = {"processing", "needs_review", "ready_for_commit", "error", "no_documents"}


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
    translation_text_de: str | None = None
    invoices_text_original: str | None = None
    invoice_text_german: str | None = None
    pipeline_state: dict | None = None
    is_broken: bool = False
    existing_document_id: str | None = None
    resolved_document_id: str | None = None
    existing_document_file_available: bool = False
    is_duplicate: bool
    exclude_from_commit: bool = False
    exclude_reason_code: str | None = None
    invoice_prefill: dict | None = None
    invoice_field_meta: dict | None = None
    invoice_fillable_fields: list[str] = Field(default_factory=list)
    invoice_fillable_count: int = 0
    invoice_fillable_total: int = 0
    language_detected: str | None = None
    doc_type_confidence: float | None = None
    required_missing: list[str] = Field(default_factory=list)
    validation_flags: list[str] = Field(default_factory=list)
    finalize_contract: dict | None = None
    finalize_contract_complete: bool = False
    logical_complete_count: int = 0
    logical_complete_total: int = 0
    analysis_status: str | None = None
    analysis_flags: list[str] = Field(default_factory=list)
    analysis_error: str | None = None
    ocr_engine: str | None = None
    ocr_engine_label: str | None = None
    dedupe_scope: str | None = None
    hash_seen_before_count: int = 0
    document_prefill: dict | None = None
    document_fillable_fields: list[str] = Field(default_factory=list)
    document_fillable_count: int = 0
    document_fillable_total: int = 0
    document_subtype: str | None = None
    timesheet_needs_vision: bool = False
    timesheet_extraction_quality: str | None = None
    timesheet_page_index: int | None = None
    timesheet_page_count: int | None = None
    override_entity_kind: str | None = None
    override_prematch_entity_id: str | None = None
    override_prematch_label: str | None = None
    order_direction: str | None = None
    order_bucket: str | None = None
    contract_subtype: str | None = None
    contract_signature_status: str | None = None
    contract_bucket: str | None = None
    parent_contract_hint: str | None = None
    preview_cache_stale: bool = False
    preview_pdf_available: bool = False
    source_file_path: str | None = None
    source_original_filename: str | None = None
    source_mime_type: str | None = None
    office_source_note: str | None = None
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
    body_text: str | None = None
    body_html: str | None = None
    body_content_type: str | None = None
    signature_text: str | None = None
    classification_type: str
    classification_label_de: str | None = None
    classification_target_table: str | None = None
    storage_concept_status: str | None = None
    storage_concept_label: str | None = None
    entity_kind: str
    prematch_entity_id: str | None = None
    prematch_label: str | None = None
    prematch_confidence: float | None = None
    prematch_reason: str | None = None
    matching_status: str
    matching_score: float | None = None
    matching_quality: str | None = None
    matching_reasons: dict | None = None
    identity_source: str | None = None
    identity_conflict: bool = False
    classification_source: str | None = None
    ocr_ready: bool = False
    has_attachments: bool
    attachment_count: int
    processing_state: str
    committed_at: datetime | None = None
    stage_timeline: list[dict] = Field(default_factory=list)
    invoice_fillable_count: int = 0
    invoice_fillable_total: int = 0
    document_fillable_count: int = 0
    document_fillable_total: int = 0
    ocr_done_count: int = 0
    ocr_failed_count: int = 0
    ocr_total_count: int = 0
    is_ready_for_stage_list: bool = False
    stage_processing_status: str = "processing"
    stage_ready_reason_codes: list[str] = Field(default_factory=list)
    mail_matching_preview: dict | None = None
    document_matching_summary: dict | None = None
    existing_document_id_for_type: str | None = None
    existing_document_valid_until: str | None = None
    iasp_related: bool = False
    iasp_mandant_invoice: bool = False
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


class EmailStageRunProgressResponse(BaseModel):
    run_id: UUID
    mailbox: str
    status: str
    current_phase: str
    phase_reason: str | None = None
    last_progress_at: datetime | None = None
    is_stale: bool = False
    stale_for_seconds: int = 0
    phases: dict = Field(default_factory=dict)
    reconstruction_gate: dict = Field(default_factory=dict)
    counters: dict = Field(default_factory=dict)
    item_counts: dict = Field(default_factory=dict)
    attachment_counts: dict = Field(default_factory=dict)


class EmailStageLiveCheckRead(BaseModel):
    name: str
    title: str
    status: str
    percent: int = 0
    detail: str | None = None


class EmailStageLiveMailRead(BaseModel):
    message_id: str
    subject: str | None = None
    sender: str | None = None
    sender_email: str | None = None
    sender_name: str | None = None
    received_at: str | None = None
    mail_state: str
    last_step_at: datetime | None = None
    in_stage: bool | None = None
    stage_item_id: str | None = None
    stage_match_reason: str | None = None
    checks_done: int = 0
    checks_total: int = 0
    matching_percent: int = 0
    checks: list[EmailStageLiveCheckRead] = Field(default_factory=list)
    classification_type: str | None = None
    classification_label_de: str | None = None
    classification_target_table: str | None = None
    entity_kind: str | None = None
    prematch_label: str | None = None
    prematch_entity_id: str | None = None
    matching_status: str | None = None
    matching_quality: str | None = None
    attachment_count: int = 0
    has_attachments: bool = False
    ocr_ready: bool = False
    is_ready_for_stage_list: bool = False
    processing_state: str | None = None
    source_folder_id: str | None = None
    source_folder_name: str | None = None
    source_folder_path: str | None = None
    body_preview: str | None = None
    body_text: str | None = None
    body_html: str | None = None
    body_content_type: str | None = None
    iasp_related: bool = False
    iasp_mandant_invoice: bool = False


class EmailStageRunLiveLogResponse(BaseModel):
    run_id: UUID
    mailbox: str
    started_at: datetime | None = None
    last_event_at: datetime | None = None
    elapsed_ms: int = 0
    first_mail_latency_ms: int | None = None
    mails_read: int = 0
    mails_per_second: float = 0.0
    currently_processing_message_id: str | None = None
    items: list[EmailStageLiveMailRead] = Field(default_factory=list)


class EmailStageLiveReadTestResponse(BaseModel):
    mailbox: str
    folder_id: str | None = None
    folder_path: str | None = None
    top: int
    duration_ms: int
    messages_read: int
    with_attachments: int


class EmailStageRunStartRequest(BaseModel):
    top: int = Field(default=50, ge=1, le=50)
    mode: str = Field(default="queue", max_length=24)
    reset_stage: bool = False


class EmailStageQueueStatsResponse(BaseModel):
    mailbox: str
    pending: int = 0
    staging: int = 0
    staged: int = 0
    error: int = 0
    total: int = 0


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
    matching_reasons: dict | None = None


class EmailStageAttachmentPatchRequest(BaseModel):
    exclude_from_commit: bool | None = None
    exclude_reason_code: str | None = Field(default=None, max_length=64)
    extracted_classification: str | None = Field(default=None, max_length=64)
    # Per-attachment entity override (stored in extracted_features; does not touch mail item)
    override_entity_kind: str | None = Field(default=None, max_length=64)
    override_prematch_entity_id: str | None = Field(default=None, max_length=64)
    override_prematch_label: str | None = Field(default=None, max_length=255)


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
    takeover_suggestion: dict = Field(default_factory=dict)
    invoice_candidate: dict = Field(default_factory=dict)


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
    batch_size: int = Field(default=50, ge=1, le=100)
    enrichments_approved_by_item: dict[str, bool] = Field(default_factory=dict)


class EmailStageBatchCommitChunkResult(BaseModel):
    batch_index: int
    requested: int
    processed: int
    failed: int
    failed_item_ids: list[str] = Field(default_factory=list)
    failed_reasons: dict[str, str] = Field(default_factory=dict)


class EmailStageCommitItemResult(BaseModel):
    stage_item_id: str
    status: str
    message: str | None = None
    existing_invoice_id: str | None = None


class EmailStageBatchCommitResponse(BaseModel):
    ok: bool
    total_requested: int
    total_processed: int
    total_failed: int
    remaining: int
    chunks: list[EmailStageBatchCommitChunkResult] = Field(default_factory=list)
    item_results: list[EmailStageCommitItemResult] = Field(default_factory=list)


class EmailStageManualMergeRequest(BaseModel):
    document_ids: list[UUID] = Field(default_factory=list)
    primary_document_id: UUID | None = None


class EmailStageManualMergeResponse(BaseModel):
    ok: bool
    merged_document_id: str | None = None
    merged_file_path: str | None = None
    merged_count: int = 0


class EmailStageBatchConfirmRequest(BaseModel):
    item_ids: list[UUID] = Field(default_factory=list)
    batch_size: int = Field(default=50, ge=1, le=100)
    only_ready: bool = True
    min_matching_score: float | None = Field(default=None, ge=0.0, le=1.0)
    allow_manual_without_ocr: bool = False


class EmailStageBatchConfirmChunkResult(BaseModel):
    batch_index: int
    requested: int
    processed: int
    failed: int
    failed_item_ids: list[str] = Field(default_factory=list)
    failed_reasons: dict[str, str] = Field(default_factory=dict)
    skipped_item_ids: list[str] = Field(default_factory=list)


class EmailStageBatchConfirmResponse(BaseModel):
    ok: bool
    total_requested: int
    total_processed: int
    total_failed: int
    total_skipped: int
    chunks: list[EmailStageBatchConfirmChunkResult] = Field(default_factory=list)


class EmailStageConfirmRequest(BaseModel):
    only_ready: bool = True
    min_matching_score: float | None = Field(default=None, ge=0.0, le=1.0)
    allow_manual_without_ocr: bool = False


class EmailStageAttachmentAnalyzeRequest(BaseModel):
    force: bool = False
    force_vision: bool = False
    retry_reason: str | None = None


class EmailStageAttachmentAnalyzeResponse(BaseModel):
    attachment_id: str
    ocr_status: str
    ocr_text: str | None = None
    translation_text_de: str | None = None
    pipeline_state: dict = Field(default_factory=dict)
    classification_hint: str | None = None
    confidence: float = 0.0
    reasons: list[str] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)
    required_missing: list[str] = Field(default_factory=list)
    validation_flags: list[str] = Field(default_factory=list)


class EmailStageSplitPagesRequest(BaseModel):
    document_type_code: str | None = None


class EmailStageSplitPagesResponse(BaseModel):
    stage_item_id: str
    pages_created: int
    total_pages: int
    parent_attachment_id: str


class EmailStageAttachmentPrefillRequest(BaseModel):
    document_type_code: str
    entity_kind: str | None = None
    prematch_entity_id: UUID | None = None
    prematch_label: str | None = None
    prematch_contact_id: UUID | None = None
    mail_classification: str | None = None
    fields: dict = Field(default_factory=dict)
    force_refresh: bool = False


class EmailStageCommittedPrefillRequest(BaseModel):
    document_type_code: str
    entity_kind: str | None = None
    prematch_entity_id: UUID | None = None
    prematch_label: str | None = None
    prematch_contact_id: UUID | None = None
    mail_classification: str | None = None
    fields: dict = Field(default_factory=dict)
    force_refresh: bool = False


class EmailStageAttachmentPrefillResponse(BaseModel):
    attachment_id: str
    document_type_code: str
    prefill: dict = Field(default_factory=dict)
    field_meta: dict = Field(default_factory=dict)
    required_missing: list[str] = Field(default_factory=list)
    validation_flags: list[str] = Field(default_factory=list)
    classification_source: str = ""
    cache_hit: bool = False
    fillable_count: int = 0
    fillable_total: int = 0
    commit_eligible: bool = False
    edge_case_report: dict = Field(default_factory=dict)
    blocking_reasons: list[str] = Field(default_factory=list)


class EmailStageBulkReclassificationRequest(BaseModel):
    limit: int = Field(default=300, ge=1, le=1000)
    only_staged: bool = True
    full_scan: bool = True


class EmailStageBulkReclassificationResponse(BaseModel):
    ok: bool
    processed: int
    failed: int
    remaining: int
    failed_attachment_ids: list[str] = Field(default_factory=list)


class EmailStageSoftResetRequest(BaseModel):
    include_archived: bool = True
    requeue_ocr_failed: bool = True


class EmailStageSoftResetResponse(BaseModel):
    ok: bool
    reset_items: int
    requeued_attachments: int
    broken_attachments: int


class EmailStageTrackingResponse(BaseModel):
    total_stage: int
    total_archived: int
    ocr_failed: int
    missing_files: int
    running_runs: int = 0
    stale_running_runs: int = 0
    running_run_ids: list[str] = Field(default_factory=list)
    matching_checks: dict = Field(default_factory=dict)
    broken_attachment_ids_sample: list[str] = Field(default_factory=list)
    ocr_failure_breakdown: dict[str, int] = Field(default_factory=dict)
    ocr_alert: dict | None = None
    openai_live_status: dict | None = None
    ocr_policy: dict | None = None
    ocr_engine_breakdown: dict[str, int] = Field(default_factory=dict)


class EmailStageCancelRunningRunsRequest(BaseModel):
    stale_only: bool = True
    stale_after_seconds: int | None = Field(default=None, ge=30, le=86400)


class EmailStageCancelRunningRunsResponse(BaseModel):
    ok: bool
    stale_only: bool
    running_before: int
    cancelled: int
    cancelled_run_ids: list[str] = Field(default_factory=list)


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


class MailArchiveItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    message_id_o365: str
    internet_message_id: str | None = None
    message_folder: str | None = None
    message_sender_email: str | None = None
    message_sender_name: str | None = None
    message_subject: str | None = None
    message_text: str | None = None
    message_mailbox: str
    classification_type: str | None = None
    entity_kind: str | None = None
    matching_score: float | None = None
    matching_quality: str | None = None
    processing_state: str
    committed_at: datetime | None = None
    source_stage_item_id: UUID | None = None
    created_at: datetime


class MailArchiveListResponse(BaseModel):
    total: int
    items: list[MailArchiveItemRead]


class MailboxFolderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    mailbox: str
    folder_id_o365: str
    parent_folder_id_o365: str | None = None
    display_name: str
    relative_path: str
    depth: int
    is_selectable: bool
    message_count: int
    latest_message_date: datetime | None = None


class MailboxFolderListResponse(BaseModel):
    total: int
    items: list[MailboxFolderRead]


class MailboxMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    mailbox: str
    message_id_o365: str
    internet_message_id: str | None = None
    conversation_id: str | None = None
    thread_key: str | None = None
    folder_id_o365: str | None = None
    folder_path: str | None = None
    direction: str | None = None
    sender_email: str | None = None
    sender_name: str | None = None
    subject: str | None = None
    message_date: datetime | None = None
    has_attachments: bool
    classification_type: str | None = None
    entity_kind: str | None = None
    matching_score: float | None = None
    processing_state: str


class MailboxMessageListResponse(BaseModel):
    total: int
    items: list[MailboxMessageRead]


class MailboxThreadRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    mailbox: str
    thread_key: str
    subject_normalized: str | None = None
    last_message_date: datetime | None = None
    message_count: int
    participants_json: dict | None = None


class MailboxThreadListResponse(BaseModel):
    total: int
    items: list[MailboxThreadRead]


class MailboxThreadDetailResponse(BaseModel):
    thread: MailboxThreadRead
    messages: list[MailboxMessageRead]


class MailboxAttachmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    attachment_name: str
    mime_type: str | None = None
    size_bytes: int | None = None
    file_hash: str
    document_id: UUID | None = None
    storage_data_table: str | None = None
    storage_ref_id: UUID | None = None
    classification_type: str | None = None
    viewer_kind: str | None = None


class MailboxMatchRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    entity_type: str
    entity_id: str | None = None
    confidence: float | None = None
    reason: str | None = None
    is_primary: bool


class MailboxRecipientRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    recipient_type: str
    recipient_email: str
    recipient_name: str | None = None


class MailboxMessageDetailRead(MailboxMessageRead):
    folder_path: str | None = None
    direction: str | None = None
    body_text: str | None = None
    body_html: str | None = None
    received_at: datetime | None = None
    sent_at: datetime | None = None
    attachments: list[MailboxAttachmentRead] = Field(default_factory=list)
    matches: list[MailboxMatchRead] = Field(default_factory=list)
    recipients: list[MailboxRecipientRead] = Field(default_factory=list)


class MailboxComposeUploadResponse(BaseModel):
    upload_id: str
    filename: str
    mime_type: str | None = None
    size_bytes: int


class MailboxSendRequest(BaseModel):
    to: list[str] = Field(default_factory=list)
    cc: list[str] = Field(default_factory=list)
    bcc: list[str] = Field(default_factory=list)
    subject: str
    body_text: str = ""
    body_html: str | None = None
    document_type_code: str | None = None
    entity_kind: str | None = None
    attachment_upload_ids: list[str] = Field(default_factory=list)


class MailboxSendResponse(BaseModel):
    status: str
    email_id: UUID | None = None
    message: str | None = None


class MailboxReplyRequest(BaseModel):
    body_text: str = ""
    body_html: str | None = None
    document_type_code: str | None = None
    attachment_upload_ids: list[str] = Field(default_factory=list)


class MailboxReplyResponse(BaseModel):
    status: str
    email_id: UUID | None = None
    message: str | None = None
