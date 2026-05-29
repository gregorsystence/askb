"""Finanzen payments Pydantic schemas."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PaymentQueuePreviewItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    bb_external_id: str | None = None
    booking_date: date | None = None
    amount: Decimal | None = None
    direction: str | None = None
    counterparty_name: str | None = None
    counterparty_iban: str | None = None
    purpose: str | None = None


class PaymentQueueErrorItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    bb_external_id: str | None = None
    booking_date: date | None = None
    counterparty_name: str | None = None
    last_error: str | None = None


class PaymentMatchCandidateRead(BaseModel):
    kind: str
    id: str
    label: str
    score: float
    source: str
    bank_account_id: str | None = None
    invoice_id: str | None = None
    invoice_nr: str | None = None
    reference: str | None = None


class PaymentCsvReferenceRead(BaseModel):
    id: str
    source_filename: str
    source_bank_profile: str
    booking_date: str | None = None
    amount: float | None = None
    counterparty_name: str | None = None
    counterparty_iban: str | None = None
    account_holder_name: str | None = None
    own_account_label: str | None = None
    match_status: str
    match_method: str | None = None
    match_confidence: float | None = None
    match_notes: str | None = None
    enriched_at: str | None = None
    matched_queue_id: str | None = None
    matched_account_payment_id: str | None = None
    candidate_confidence: float | None = None
    candidate_notes: str | None = None


class PaymentBankAccountDisplay(BaseModel):
    """Resolved banking_accounts row for stage list (linked / recorded / missing)."""
    status: str
    bank_account_id: str | None = None
    iban: str | None = None
    bankname: str | None = None
    bic: str | None = None
    account_holder_name: str | None = None
    owner_kind: str | None = None
    owner_matches_entity: bool = False
    is_inhaber_private: bool = False
    source: str | None = None


class PaymentOwnBankDisplay(BaseModel):
    bankname: str | None = None
    iban: str | None = None
    account_holder_name: str | None = None
    mandant_id: UUID | None = None
    mandant_label: str | None = None
    own_bank_account_id: UUID | None = None


class PaymentBbStatusResponse(BaseModel):
    bb_reachable: bool = False
    bb_configured: bool = False
    bb_error: str | None = None
    pending: int = 0
    staged: int = 0
    committed: int = 0
    error: int = 0
    queue_total: int = 0
    work_queue_open: int = 0
    imported_committed: int = 0
    payments_db_count: int = 0
    last_sync_at: datetime | None = None
    last_sync_error: str | None = None
    last_seen: int = 0
    last_inserted: int = 0


class PaymentQueueStatsResponse(BaseModel):
    pending: int = 0
    staged: int = 0
    committed: int = 0
    error: int = 0
    work_queue_open: int = 0
    imported_committed: int = 0
    payments_db_count: int = 0
    preview: list[PaymentQueuePreviewItem] = Field(default_factory=list)
    last_sync_error: str | None = None
    last_synced_at: datetime | None = None
    commit_enabled: bool = False
    csv_total: int = 0
    csv_matched_bb: int = 0
    csv_unmatched: int = 0
    csv_conflict: int = 0
    bb_with_csv_match: int = 0
    bb_without_csv_match: int = 0


class PaymentRunProgressRow(BaseModel):
    queue_id: UUID | None = None
    bb_external_id: str | None = None
    booking_date: date | None = None
    amount: Decimal | None = None
    counterparty_name: str | None = None
    counterparty_iban: str | None = None
    purpose: str | None = None


class PaymentRunProgressRead(BaseModel):
    run_id: UUID
    status: str
    cursor_index: int = 0
    total_seen: int = 0
    total_inserted: int = 0
    total_failed: int = 0
    last_error: str | None = None
    current_row: PaymentRunProgressRow | None = None
    next_rows: list[PaymentRunProgressRow] = Field(default_factory=list)


class PaymentStageItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    run_id: UUID | None
    queue_id: UUID | None = None
    bb_external_id: str | None = None
    booking_date: date | None
    value_date: date | None
    amount: Decimal | None
    currency: str
    direction: str | None
    counterparty_name: str | None
    counterparty_iban: str | None
    counterparty_bic: str | None
    account_holder_name: str | None = None
    purpose: str | None
    own_iban: str | None = None
    own_bic: str | None = None
    own_account_holder: str | None = None
    own_bank_account_id: UUID | None = None
    mandant_id: UUID | None = None
    own_bank_display: PaymentOwnBankDisplay | None = None
    entity_kind: str | None
    entity_id: UUID | None
    entity_label: str | None = None
    entity_role: str | None
    bank_account_id: UUID | None
    bank_account_status: str | None = None
    bank_account_display: PaymentBankAccountDisplay | None = None
    invoice_id: UUID | None = None
    invoice_nr_extracted: str | None = None
    invoice_match_confidence: Decimal | None = None
    bb_posting_account: str | None = None
    match_score: float | None = None
    match_source: str | None = None
    match_candidates: list[PaymentMatchCandidateRead] = Field(default_factory=list)
    review_complete: bool = False
    suggested_bank_account: dict | None
    matching_status: str
    matching_reasons: dict | None
    field_signals: dict | None
    commit_eligible: bool
    blocking_reasons: list | None
    processing_state: str
    last_error: str | None = None
    payment_matching_preview: dict | None = None
    csv_reference: PaymentCsvReferenceRead | None = None
    csv_match_status: str | None = None
    csv_candidates: list[PaymentCsvReferenceRead] = Field(default_factory=list)


class PaymentCsvLinkRequest(BaseModel):
    reference_id: UUID
    queue_id: UUID


class PaymentRunStartRequest(BaseModel):
    mandant_id: UUID | None = None
    date_from: date | None = None
    date_to: date | None = None
    direction: str | None = "all"
    top: int = 150


class PaymentStageItemUpdate(BaseModel):
    entity_kind: str | None = None
    entity_id: UUID | None = None
    bank_account_id: UUID | None = None
    invoice_id: UUID | None = None
    bb_posting_account: str | None = None
    prematch_contact_id: UUID | None = None
    prematch_contact_label: str | None = None
    account_holder_name: str | None = None


class PaymentRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    status: str
    mode: str
    cursor_index: int = 0
    total_seen: int = 0
    total_inserted: int = 0
    total_failed: int = 0
    started_at: datetime | None = None
    finished_at: datetime | None = None
    last_error: str | None = None
    filters_json: dict | None = None


class PaymentRunLiveLogRead(BaseModel):
    run_id: UUID
    status: str
    total_seen: int
    total_inserted: int
    total_failed: int = 0
    last_error: str | None = None
    currently_processing_queue_id: UUID | None = None
    items: list[PaymentStageItemRead]


class PaymentStageItemsListResponse(BaseModel):
    run_id: UUID | None = None
    items: list[PaymentStageItemRead]
    total: int = 0


class PaymentReclassifyBatchRequest(BaseModel):
    item_ids: list[UUID] = Field(default_factory=list)


class PaymentListItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    booking_date: date | None
    value_date: date | None
    amount: Decimal | None
    currency: str
    direction: str | None
    counterparty_name: str | None
    counterparty_iban: str | None
    counterparty_bic: str | None = None
    entity_kind: str | None
    entity_id: UUID | None
    entity_label: str | None = None
    account_holder_name: str | None = None
    bank_account_id: UUID | None = None
    bank_account_display: PaymentBankAccountDisplay | None = None
    own_iban: str | None = None
    own_account_holder: str | None = None
    own_bank_account_id: UUID | None = None
    mandant_id: UUID | None = None
    own_bank_display: PaymentOwnBankDisplay | None = None
    invoice_nr_extracted: str | None = None
    bb_posting_account: str | None = None
    matching_status: str
    purpose: str | None


class PaymentListResponse(BaseModel):
    items: list[PaymentListItemRead]
    total: int
    page: int
    page_size: int


class PaymentRunStartResponse(BaseModel):
    run_id: str
    total_seen: int
    total_inserted: int
    pending_before_run: int = 0
    queue_empty: bool = False


class PaymentCommitItemResult(BaseModel):
    stage_item_id: str
    status: str
    message: str = ""


class PaymentCommitBatchResponse(BaseModel):
    committed: int
    already_committed: int = 0
    skipped: int
    errors: list[str]
    item_results: list[PaymentCommitItemResult] = Field(default_factory=list)
    dry_run: bool = False
    commit_enabled: bool = False
