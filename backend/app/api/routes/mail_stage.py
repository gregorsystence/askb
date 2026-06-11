"""Mail Stage-1 alias endpoints (same behavior as email-stage)."""
from __future__ import annotations

import json
import logging
import mimetypes
import threading
from pathlib import Path
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import MultipleResultsFound
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_current_user_from_bearer_or_query
from app.core.config import get_settings
from app.core.db import SessionLocal, get_db
from app.models.document import Document
from app.models.documents_email import (
    DocumentsEmailAttachment,
    DocumentsEmailMatch,
    DocumentsEmailRecipient,
)
from app.models.mail_stage import MailStageAttachment, MailStageItem, MailStageRun
from app.models.mail_to_classify import MailToClassify
from app.models.user import User
from app.schemas.email_stage import (
    EmailStageAttachmentAnalyzeRequest,
    EmailStageAttachmentAnalyzeResponse,
    EmailStageAttachmentPrefillRequest,
    EmailStageAttachmentPrefillResponse,
    EmailStageCommittedPrefillRequest,
    EmailStageAttachmentPatchRequest,
    EmailStageBatchConfirmRequest,
    EmailStageBatchConfirmResponse,
    EmailStageBatchCommitRequest,
    EmailStageBatchCommitResponse,
    EmailStageBulkReclassificationRequest,
    EmailStageBulkReclassificationResponse,
    EmailStageSoftResetRequest,
    EmailStageSoftResetResponse,
    EmailStageTrackingResponse,
    EmailStageAttachmentRepairRequest,
    EmailStageAttachmentRepairResponse,
    EmailStageCronStatePatchRequest,
    EmailStageCronStateRead,
    EmailStageKpiResponse,
    EmailStageCancelRunningRunsRequest,
    EmailStageCancelRunningRunsResponse,
    EmailStageConfirmRequest,
    EmailStageActionEventRead,
    EmailStageActionRequest,
    EmailStageActionResponse,
    EmailStageAttachmentRead,
    EmailStageItemPatchRequest,
    EmailStageItemRead,
    EmailStageListResponse,
    EmailStagePreflightResponse,
    EmailStageQueueStatsResponse,
    EmailStageReconciliationResponse,
    EmailStageRunRead,
    EmailStageRunProgressResponse,
    EmailStageRunLiveLogResponse,
    EmailStageRunStartRequest,
    EmailStageScanRequest,
    EmailStageScanResponse,
    EmailStageResearchResponse,
    MailboxFolderListResponse,
    MailboxFolderRead,
    MailboxMessageDetailRead,
    MailboxMessageListResponse,
    MailboxMessageRead,
    MailboxComposeUploadResponse,
    MailboxReplyRequest,
    MailboxReplyResponse,
    MailboxSendRequest,
    MailboxSendResponse,
    MailboxAttachmentRead,
    MailboxMatchRead,
    MailboxRecipientRead,
    MailboxThreadDetailResponse,
    MailboxThreadListResponse,
    MailboxThreadRead,
    MailArchiveListResponse,
    MailArchiveItemRead,
    EmailStageLiveReadTestResponse,
    EmailStageManualMergeRequest,
    EmailStageManualMergeResponse,
    EmailStageSplitPagesRequest,
    EmailStageSplitPagesResponse,
)
from app.services.invoice_amount_extract import reconcile_invoice_amount_fields
from app.services.ocr_failure_utils import derive_analysis_error
from app.services.ocr_fallback import ocr_engine_label, resolve_attachment_ocr_engine
from app.services.matchers.email_bool import INVOICE_CLASSIFICATIONS, effective_doc_type_code
from app.services.email_stage import (
    analyze_stage_attachment,
    apply_stage_item_action,
    batch_confirm_stage_items,
    batch_commit_stage_items,
    build_stage_kpis,
    build_queue_stats,
    build_queue_graph_reconciliation,
    build_reconciliation,
    get_cron_state,
    patch_cron_state,
    process_pending_attachment_enrichment,
    prefill_stage_attachment,
    split_stage_attachment_pages,
    repair_stage_items_missing_attachments,
    run_bulk_reclassification,
    soft_reset_stage_items,
    build_stage_tracking,
    build_stage_item_research,
    create_stage_run,
    get_stage_run,
    build_run_progress,
    build_run_live_log,
    build_attachment_invoice_preview,
    build_attachment_document_preview,
    _invoice_fillable_counts_from_features,
    _invoice_preview_cache_is_stale,
    _rebuild_invoice_preview_cache,
    _refresh_attachment_preview_cache,
    cancel_running_runs,
    get_latest_running_run,
    list_running_runs,
    list_stage_action_events,
    list_stage_attachments,
    list_stage_items,
    ensure_mail_stage_attachments_schema,
    ensure_stage_attachment_file_available,
    list_mail_archive,
    list_mailbox_folders,
    list_mailbox_messages,
    count_mailbox_messages,
    list_mailbox_threads,
    get_mailbox_thread_detail,
    get_mailbox_message_detail,
    build_mailbox_message_detail_response,
    resolve_mailbox_attachment_file,
    send_mailbox_message,
    reply_mailbox_message,
    store_mailbox_compose_upload,
    preflight_mailbox,
    reset_staged_items_for_mailbox,
    purge_blocked_folder_stage_and_queue,
    run_mailbox_live_read_test,
    run_stage_ingestion_full,
    scan_mailbox_stage1,
    confirm_stage_item,
    upsert_invoice_for_stage_attachment,
    upsert_contract_for_stage_attachment,
    upsert_order_for_stage_attachment,
    upsert_invoice_attachment_for_stage_attachment,
    update_run_status,
    update_stage_item,
    update_stage_attachment,
    merge_invoice_documents_manual,
    get_timesheet_domain_concept,
    _hard_delete_stage_runtime_data,
    _cleanup_mail_to_classify_on_commit,
)
from app.services.iasp_exclude import add_iasp_exclusion as _iasp_add_exclusion
from app.services.graph_mail import GraphMailError
from app.services.document_office_convert import is_office_document
from app.services.image_document_convert import is_raster_image_document
from app.services import document_invoices


settings = get_settings()
router = APIRouter(prefix="/mail-stage", tags=["mail-stage"])
logger = logging.getLogger(__name__)

INVOICE_PREFILL_FIELDS = [
    "sender_name",
    "sender_firstname",
    "sender_company",
    "sender_street",
    "sender_hausnr",
    "sender_plz",
    "sender_city",
    "sender_country",
    "sender_email",
    "recipient_name",
    "recipient_firstname",
    "recipient_company",
    "recipient_street",
    "recipient_hausnr",
    "recipient_city",
    "recipient_plz",
    "recipient_country",
    "invoice_nr",
    "invoice_date",
    "value_net_euro",
    "value_vat_euro",
    "value_gross_euro",
    "tax_exchange",
]


def _has_prefill_value(value) -> bool:
    if isinstance(value, bool):
        return True
    if value is None:
        return False
    return str(value).strip() != ""


def _default_mailbox() -> str:
    value = settings.ms_graph_mailbox_user or "kai@askb.eu"
    return str(value).strip() or "kai@askb.eu"


def _resolve_local_file_by_hash(db: Session, *, file_hash: str | None) -> tuple[Path | None, str | None]:
    from app.services import document_file_resolver as file_resolver
    from app.services import document_invoices as document_invoices_service

    hash_value = str(file_hash or "").strip()
    if not hash_value:
        return None, None

    try:
        invoice = document_invoices_service.get_invoice_by_content_hash(db, content_hash=hash_value)
    except MultipleResultsFound:
        # Duplicate non-deleted invoice rows can share a content hash (e.g. re-imports
        # / enriched duplicates). A raised lookup must never collapse the whole stage
        # attachment payload to the minimal shape (which silently drops invoice_prefill).
        # Fall back to the most recent matching invoice row.
        invoice = (
            db.execute(
                select(document_invoices_service.DocumentInvoice)
                .where(
                    document_invoices_service.DocumentInvoice.content_hash == hash_value,
                    document_invoices_service.DocumentInvoice.deleted_at.is_(None),
                )
                .order_by(document_invoices_service.DocumentInvoice.created_at.desc())
            )
            .scalars()
            .first()
        )
    if invoice is not None:
        resolved = file_resolver.resolve_invoice_file(db, invoice)
        if resolved.exists and resolved.path:
            return resolved.path, str(invoice.document_id) if invoice.document_id else None

    docs = db.execute(
        select(Document)
        .where(
            Document.content_hash == hash_value,
            Document.deleted_at.is_(None),
            Document.file_path.is_not(None),
        )
        .order_by(Document.created_at.desc())
    ).scalars().all()
    fallback_doc_id: str | None = None
    for doc in docs:
        if fallback_doc_id is None:
            fallback_doc_id = str(doc.id)
        resolved = file_resolver.resolve_document_file(doc, db=db)
        if resolved.exists and resolved.path:
            return resolved.path, str(doc.id)
    return None, fallback_doc_id


def _derive_analysis_status(
    *,
    ocr_status: str | None,
    features: dict,
    flags: list[str],
) -> str:
    contract = features.get("pipeline_state", {}).get("contract") if isinstance(features.get("pipeline_state"), dict) else {}
    if isinstance(contract, dict):
        status = str(contract.get("analysis_status") or "").strip()
        if status in {"ready", "pending", "processing", "error"}:
            return status
    if any(str(f).startswith("analyze_failed:") for f in flags):
        return "error"
    if any(
        str(f).startswith(prefix)
        for f in flags
        for prefix in ("vision_error:", "local_ocr_error:")
    ):
        return "error"
    normalized = str(ocr_status or "queued")
    if normalized == "failed":
        return "error"
    if normalized == "done":
        return "ready"
    if normalized == "processing":
        return "processing"
    return "pending"


def _apply_office_attachment_payload(payload: dict[str, Any], *, features: dict[str, Any], attachment: MailStageAttachment) -> None:
    preview_raw = features.get("preview_pdf_path")
    preview_exists = bool(preview_raw and Path(str(preview_raw)).exists())
    payload["preview_pdf_available"] = preview_exists
    payload["source_file_path"] = features.get("source_file_path") or attachment.storage_path
    payload["source_original_filename"] = features.get("source_original_filename") or attachment.attachment_name
    payload["source_mime_type"] = features.get("source_mime_type") or attachment.mime_type
    if preview_exists and payload.get("source_original_filename"):
        payload["office_source_note"] = (
            f"Original: {payload['source_original_filename']} (Word-Dokument, referenziert)"
        )
    else:
        payload["office_source_note"] = None


def _minimal_stage_attachment_payload(
    attachment: MailStageAttachment,
    *,
    enrich_error: str | None = None,
) -> dict[str, Any]:
    """File-first payload: attachments must always list even when preview/matching fails."""
    payload = EmailStageAttachmentRead.model_validate(attachment).model_dump()
    features = attachment.extracted_features or {}
    flags = list(features.get("analysis_flags") or [])
    if enrich_error:
        flags.append(f"preview_enrich_failed:{enrich_error}")
    local_file_exists = Path(str(attachment.storage_path or "")).exists()
    payload["translation_text_de"] = features.get("translation_text_de")
    payload["invoices_text_original"] = features.get("invoices_text_original")
    payload["invoice_text_german"] = features.get("invoice_text_german") or features.get("translation_text_de")
    # Per-attachment entity overrides (stored in extracted_features)
    payload["override_entity_kind"] = features.get("override_entity_kind") or None
    payload["override_prematch_entity_id"] = features.get("override_prematch_entity_id") or None
    payload["override_prematch_label"] = features.get("override_prematch_label") or None
    payload["pipeline_state"] = features.get("pipeline_state") or {}
    payload["analysis_flags"] = flags
    payload["analysis_status"] = _derive_analysis_status(
        ocr_status=attachment.ocr_status,
        features=features,
        flags=flags,
    )
    payload["analysis_error"] = derive_analysis_error(flags)
    engine = str(features.get("ocr_engine") or resolve_attachment_ocr_engine(flags) or "none")
    payload["ocr_engine"] = engine
    payload["ocr_engine_label"] = ocr_engine_label(engine)
    payload["is_broken"] = ("file_missing_broken" in flags) or (not local_file_exists)
    payload["existing_document_file_available"] = local_file_exists and not payload["is_broken"]
    payload["invoice_prefill"] = {}
    payload["invoice_field_meta"] = {}
    payload["invoice_fillable_fields"] = []
    payload["invoice_fillable_count"] = 0
    payload["invoice_fillable_total"] = 0
    payload["document_prefill"] = {}
    payload["document_fillable_fields"] = []
    payload["document_fillable_count"] = 0
    payload["document_fillable_total"] = 0
    payload["required_missing"] = []
    payload["validation_flags"] = list(flags)
    payload["finalize_contract"] = {}
    payload["finalize_contract_complete"] = False
    payload["logical_complete_count"] = 0
    payload["logical_complete_total"] = 0
    _apply_office_attachment_payload(payload, features=features, attachment=attachment)
    return payload


def _normalize_email_simple(value: Any) -> str:
    return str(value or "").strip().lower()


def _normalize_email_dotless(value: Any) -> str:
    """Lowercase + strip + drop dots in the local part.

    Accounting/portal addresses vary the local-part dotting (`nyk.damian@x` vs
    `nykdamian@x`); without this normalization the party-conflict guard fires false
    positives and triggers needless cache rebuilds.
    """
    norm = _normalize_email_simple(value)
    if "@" not in norm:
        return norm
    local, _, domain = norm.partition("@")
    return f"{local.replace('.', '')}@{domain}"


def _item_identity_emails(db: Session, item: MailStageItem) -> set[str]:
    """Dot-normalized emails of the matched counterparty (the prematched ENTITY).

    Deliberately NOT the mail sender: invoices are frequently forwarded by an
    accountant, so the mail sender is not the counterparty. We source emails from the
    matched entity row (subunternehmer/lieferant) plus the persisted identity match
    basis, so the guard compares the cached invoice sender against the real entity.
    """
    emails: set[str] = set()
    reasons = getattr(item, "matching_reasons", None) or {}
    bases = [
        ((reasons.get("entscheidung") or {}).get("identity_match_basis") or {}),
    ]
    for cand in ((reasons.get("abgleich") or {}).get("identity_candidates") or []):
        if isinstance(cand, dict) and isinstance(cand.get("identity_match_basis"), dict):
            bases.append(cand["identity_match_basis"])
    for basis in bases:
        entity = basis.get("entity") if isinstance(basis, dict) else None
        if not isinstance(entity, dict):
            continue
        for key, val in entity.items():
            if "email" in str(key).lower():
                nv = _normalize_email_dotless(val)
                if nv:
                    emails.add(nv)
    # Robust completeness: read the entity's own email columns directly.
    kind = str(getattr(item, "entity_kind", "") or "").strip()
    eid = getattr(item, "prematch_entity_id", None)
    if eid:
        try:
            if kind == "subunternehmer":
                from app.models.contractor import Contractor

                row = db.get(Contractor, eid)
                for attr in ("contractor_email", "contractor_email_alt_1", "contractor_email_alt_2"):
                    nv = _normalize_email_dotless(getattr(row, attr, None)) if row else ""
                    if nv:
                        emails.add(nv)
            elif kind == "lieferant":
                from app.models.supplier import Supplier

                row = db.get(Supplier, eid)
                nv = _normalize_email_dotless(getattr(row, "email", None)) if row else ""
                if nv:
                    emails.add(nv)
        except Exception:
            pass
    return emails


_PARTY_PREFILL_FIELDS = (
    "sender_name",
    "sender_firstname",
    "sender_company",
    "sender_street",
    "sender_hausnr",
    "sender_plz",
    "sender_city",
    "sender_country",
    "recipient_name",
    "recipient_firstname",
    "recipient_company",
    "recipient_street",
    "recipient_hausnr",
    "recipient_plz",
    "recipient_city",
    "recipient_country",
)
# Sources that the current policy engine never emits for party fields. A cached
# prefill carrying these on a party field is residue from retired prefill logic
# (e.g. mis-mapped db_history giving street="Eur" / plz="2025") and must be rebuilt.
_RETIRED_PARTY_PREFILL_SOURCES = {"db_history"}


def _invoice_cache_has_legacy_party_source(cached: dict[str, Any]) -> bool:
    """True if a cached party field was filled from a source the current engine retired."""
    field_meta = dict((cached or {}).get("field_meta") or {})
    prefill = dict((cached or {}).get("prefill") or {})
    for field in _PARTY_PREFILL_FIELDS:
        if str(prefill.get(field) or "").strip() in ("", "None"):
            continue
        meta = field_meta.get(field)
        source = str((meta or {}).get("source") or "").strip().lower()
        if source in _RETIRED_PARTY_PREFILL_SOURCES:
            return True
    return False


def _invoice_cache_party_conflicts(db: Session, item: MailStageItem, cached: dict[str, Any]) -> bool:
    """Detect a poisoned invoice preview cache whose sender belongs to a different entity.

    Scope: incoming subcontractor/supplier invoices with a resolved prematch entity.
    The cached sender_email is compared (dot-normalized) against the matched ENTITY's
    emails — never the mail sender (accountant forwarding). Used only as an extra
    staleness trigger; the existing rebuild path regenerates correct data. Conservative:
    only flags when the entity has known emails and none of them match.
    """
    if str(getattr(item, "entity_kind", "") or "").strip() not in ("subunternehmer", "lieferant"):
        return False
    if not getattr(item, "prematch_entity_id", None):
        return False
    prefill = dict((cached or {}).get("prefill") or {})
    cached_sender_email = _normalize_email_dotless(prefill.get("sender_email"))
    if not cached_sender_email:
        return False
    expected = _item_identity_emails(db, item)
    if not expected:
        return False
    return cached_sender_email not in expected


def _reconcile_attachment_invoice_prefill(
    payload: dict[str, Any],
    *,
    features: dict[str, Any],
    attachment: MailStageAttachment,
) -> None:
    prefill = dict(payload.get("invoice_prefill") or {})
    if not prefill:
        return
    text = (
        features.get("invoice_text_german")
        or features.get("translation_text_de")
        or attachment.ocr_text
        or ""
    )
    currency = str(prefill.get("currency") or "EUR").upper()
    reconciled = reconcile_invoice_amount_fields(prefill, currency=currency, text=text)
    payload["invoice_prefill"] = reconciled
    fillable_fields = [k for k in INVOICE_PREFILL_FIELDS if _has_prefill_value(reconciled.get(k))]
    payload["invoice_fillable_fields"] = fillable_fields
    payload["invoice_fillable_count"] = len(fillable_fields)


def _build_stage_attachment_list_payload(
    db: Session,
    *,
    item: MailStageItem,
    attachment: MailStageAttachment,
    lite: bool = False,
) -> dict[str, Any]:
    r = attachment
    payload = EmailStageAttachmentRead.model_validate(r).model_dump()
    features = r.extracted_features or {}
    flags = list(features.get("analysis_flags") or [])
    payload["translation_text_de"] = features.get("translation_text_de")
    payload["invoices_text_original"] = features.get("invoices_text_original")
    payload["invoice_text_german"] = features.get("invoice_text_german") or features.get("translation_text_de")
    payload["pipeline_state"] = features.get("pipeline_state") or {}
    local_file_exists = Path(str(r.storage_path or "")).exists()
    hash_file_path, hash_doc_id = _resolve_local_file_by_hash(db, file_hash=r.file_hash)
    payload["is_broken"] = ("file_missing_broken" in flags) or (not local_file_exists)
    payload["resolved_document_id"] = payload.get("existing_document_id") or hash_doc_id
    payload["existing_document_file_available"] = False
    payload["analysis_flags"] = flags
    payload["analysis_status"] = _derive_analysis_status(
        ocr_status=r.ocr_status,
        features=features,
        flags=flags,
    )
    payload["analysis_error"] = derive_analysis_error(flags)
    engine = str(features.get("ocr_engine") or resolve_attachment_ocr_engine(flags) or "none")
    payload["ocr_engine"] = engine
    payload["ocr_engine_label"] = ocr_engine_label(engine)
    payload["dedupe_scope"] = (features.get("dedupe_scope") if isinstance(features.get("dedupe_scope"), str) else None)
    payload["hash_seen_before_count"] = int(features.get("hash_seen_before_count") or 0)
    cached_invoice = dict(features.get("invoice_preview_cached") or {})
    cached_document = dict(features.get("document_preview_cached") or {})
    invoice_preview = cached_invoice
    document_preview = cached_document
    text_original = str(features.get("invoices_text_original") or r.ocr_text or "").strip()
    stage_code = effective_doc_type_code(
        str(features.get("classification_hint") or r.extracted_classification or item.classification_type or "").strip()
    )
    invoice_like = stage_code in INVOICE_CLASSIFICATIONS or any(
        token in str(r.attachment_name or "").lower()
        # PL invoice filenames: "rachunek_…" (bill) and "FS_…"/"FS-…" (Faktura Sprzedaży).
        for token in ("rechnung", "invoice", "faktura", "fv", "rachunek", "fs_", "fs-", "fs ")
    )
    preview_cache_stale = bool(
        r.ocr_status == "done"
        and invoice_like
        and _invoice_preview_cache_is_stale(
            cached=cached_invoice,
            text_original=text_original,
            invoice_like=True,
        )
    )
    # Poisoned-cache guard: a complete-but-wrong cached prefill (sender belongs to a
    # different entity than the matched counterparty) is not caught by field-completeness
    # staleness. Trigger a rebuild once (one-shot via repaired flag) so the form stops
    # showing a foreign party (e.g. stale LLM-conflict residue).
    if (
        not preview_cache_stale
        and r.ocr_status == "done"
        and invoice_like
        and "invoice_preview_cache_repaired" not in flags
        and (
            _invoice_cache_party_conflicts(db, item, cached_invoice)
            or _invoice_cache_has_legacy_party_source(cached_invoice)
        )
    ):
        preview_cache_stale = True
    if not lite:
        if preview_cache_stale:
            try:
                invoice_preview, document_preview = _rebuild_invoice_preview_cache(item, r)
                features = dict(r.extracted_features or {})
                features["invoice_preview_cached"] = invoice_preview
                features["document_preview_cached"] = document_preview
                repair_flags = list(features.get("analysis_flags") or [])
                if "invoice_preview_cache_repaired" not in repair_flags:
                    repair_flags.append("invoice_preview_cache_repaired")
                features["analysis_flags"] = repair_flags[-20:]
                r.extracted_features = features
                db.add(r)
                db.flush()
                try:
                    from app.services.matchers.email_bool import recompute_item_matching

                    recompute_item_matching(db, item)
                except Exception as exc:
                    logger.exception(
                        "attachment_invoice_preview_recompute_failed item_id=%s attachment_id=%s err=%s",
                        item.id,
                        r.id,
                        exc,
                    )
                preview_cache_stale = False
            except Exception as exc:
                logger.exception(
                    "attachment_invoice_preview_repair_failed item_id=%s attachment_id=%s err=%s",
                    item.id,
                    r.id,
                    exc,
                )
                flags.append(f"preview_repair_failed:{type(exc).__name__}")
        if r.ocr_status == "done" and not invoice_preview:
            try:
                invoice_preview = build_attachment_invoice_preview(item, r, allow_llm_fallback=False)
            except Exception as exc:
                logger.exception(
                    "attachment_invoice_preview_failed item_id=%s attachment_id=%s err=%s",
                    item.id,
                    r.id,
                    exc,
                )
                flags.append(f"preview_enrich_failed:{type(exc).__name__}")
                invoice_preview = {"prefill": {}, "field_meta": {}, "fillable_fields": [], "fillable_count": 0, "fillable_total": 0}
        # Staleness check: rebuild contract preview when cached preview is empty or
        # contract_extraction is missing (e.g. document committed before extraction was run).
        _contract_like = stage_code in {
            "contract", "werkvertrag", "rahmenvertrag", "nda",
            "ehs_terms", "equipmentliste", "workpackage",
            "agb_subcontractor", "contract_amendment",
        }
        _contract_preview_stale = bool(
            r.ocr_status == "done"
            and _contract_like
            and (
                not cached_document
                or not (cached_document.get("prefill") or {})
                or not features.get("contract_extraction")
            )
        )
        if _contract_preview_stale and document_preview:
            # Only force rebuild if cache is missing contract_extraction data
            cached_prefill = cached_document.get("prefill") or {}
            has_useful_data = any(
                str(cached_prefill.get(k) or "").strip()
                for k in ("contract_subtype", "contract_number", "project_number",
                          "contract_name", "document_text_german")
            )
            if has_useful_data:
                _contract_preview_stale = False
        if r.ocr_status == "done" and _contract_preview_stale:
            try:
                document_preview = build_attachment_document_preview(item, r)
                features = dict(r.extracted_features or {})
                features["document_preview_cached"] = document_preview
                r.extracted_features = features
                db.add(r)
                db.flush()
            except Exception as exc:
                logger.exception(
                    "attachment_contract_preview_rebuild_failed item_id=%s attachment_id=%s err=%s",
                    item.id,
                    r.id,
                    exc,
                )
                flags.append(f"contract_preview_rebuild_failed:{type(exc).__name__}")
        # Staleness check for timesheets: rebuild when lines and employees are
        # both absent (e.g. document was previously classified as contract/other
        # and the old preview dict is truthy but empty of extraction data).
        _timesheet_like = stage_code in {"subcontractor_timesheet", "customer_timesheet", "stundenzettel"}
        _timesheet_preview_stale = bool(
            r.ocr_status == "done"
            and _timesheet_like
            and (
                not cached_document
                or not (cached_document.get("lines") or cached_document.get("employees"))
            )
        )
        if r.ocr_status == "done" and _timesheet_preview_stale:
            try:
                _refresh_attachment_preview_cache(db, item=item, att=r)
                features = dict(r.extracted_features or {})
                document_preview = build_attachment_document_preview(item, r)
                features["document_preview_cached"] = document_preview
                r.extracted_features = features
                db.add(r)
                db.flush()
            except Exception as exc:
                logger.exception(
                    "timesheet_preview_rebuild_failed item_id=%s att_id=%s err=%s",
                    item.id,
                    r.id,
                    exc,
                )
                flags.append(f"timesheet_preview_rebuild_failed:{type(exc).__name__}")
        if r.ocr_status == "done" and not document_preview:
            try:
                document_preview = build_attachment_document_preview(item, r)
            except Exception as exc:
                logger.exception(
                    "attachment_document_preview_failed item_id=%s attachment_id=%s err=%s",
                    item.id,
                    r.id,
                    exc,
                )
                flags.append(f"preview_enrich_failed:{type(exc).__name__}")
                document_preview = {"prefill": {}, "fillable_fields": [], "fillable_count": 0, "fillable_total": 0}
    elif r.ocr_status == "done" and invoice_like and (
        not invoice_preview or not (invoice_preview.get("prefill") or {})
    ):
        # Lite serving still owes a usable invoice prefill for staged invoices. Build the
        # deterministic (no-LLM) preview so the commit form is never empty just because the
        # cache was not persisted yet (fresh scan) OR was persisted as an empty shell
        # ({"prefill": {}}) by an earlier failed/short-text run. Bounded to the expanded
        # item's invoice-like attachments; non-invoice docs stay cheap.
        try:
            invoice_preview = build_attachment_invoice_preview(item, r, allow_llm_fallback=False)
        except Exception as exc:
            logger.exception(
                "attachment_invoice_preview_lite_failed item_id=%s attachment_id=%s err=%s",
                item.id,
                r.id,
                exc,
            )
            invoice_preview = {"prefill": {}, "field_meta": {}, "fillable_fields": [], "fillable_count": 0, "fillable_total": 0}
    # Lite rebuild for purchase_order / stundenzettel — mirrors the invoice fallback above.
    # These doc types have no inline cache-staleness check, so rebuild on first lite hit.
    _order_like = stage_code in {"purchase_order", "order_attachment"}
    _zettel_like = stage_code == "stundenzettel"
    if r.ocr_status == "done" and (_order_like or _zettel_like) and not (document_preview or {}).get("prefill"):
        try:
            document_preview = build_attachment_document_preview(item, r)
        except Exception as exc:
            logger.exception(
                "document_preview_lite_rebuild_failed stage_code=%s item_id=%s att_id=%s err=%s",
                stage_code,
                item.id,
                r.id,
                exc,
            )
            document_preview = {"prefill": {}}
    payload["analysis_flags"] = flags
    payload["invoice_prefill"] = invoice_preview.get("prefill")
    payload["invoice_field_meta"] = invoice_preview.get("field_meta") or {}
    payload["invoice_fillable_fields"] = invoice_preview.get("fillable_fields") or []
    payload["invoice_fillable_count"] = int(invoice_preview.get("fillable_count") or 0)
    payload["invoice_fillable_total"] = int(invoice_preview.get("fillable_total") or 0)
    if invoice_like:
        derived_count, derived_total = _invoice_fillable_counts_from_features(features)
        payload["invoice_fillable_count"] = max(int(payload["invoice_fillable_count"]), derived_count)
        payload["invoice_fillable_total"] = max(int(payload["invoice_fillable_total"]), derived_total)
    payload["language_detected"] = invoice_preview.get("language_detected") or features.get("language_detected")
    payload["doc_type_confidence"] = (
        float(invoice_preview.get("doc_type_confidence"))
        if invoice_preview.get("doc_type_confidence") is not None
        else (float(features.get("doc_type_confidence")) if features.get("doc_type_confidence") is not None else None)
    )
    payload["required_missing"] = list(invoice_preview.get("required_missing") or [])
    payload["validation_flags"] = list(invoice_preview.get("validation_flags") or [])
    finalize_contract = dict(invoice_preview.get("finalize_contract") or {})
    payload["finalize_contract"] = finalize_contract
    payload["finalize_contract_complete"] = bool(finalize_contract.get("finalize_contract_complete"))
    payload["logical_complete_count"] = int(finalize_contract.get("logical_complete_count") or 0)
    payload["logical_complete_total"] = int(finalize_contract.get("logical_complete_total") or 0)
    document_prefill = dict(document_preview.get("prefill") or {})
    for extra_key in (
        "document_subtype",
        "lines",
        "worker_matches",
        "worker_entity_id",
        "employees",
        "direction",
        "bucket",
        "sender_type",
        "sender_reference_id",
        "mandant_id",
        "construction_site_id",
    ):
        if document_preview.get(extra_key) is not None:
            document_prefill[extra_key] = document_preview.get(extra_key)
    payload["document_prefill"] = document_prefill
    payload["document_fillable_fields"] = document_preview.get("fillable_fields") or []
    payload["document_fillable_count"] = int(document_preview.get("fillable_count") or 0)
    payload["document_fillable_total"] = int(document_preview.get("fillable_total") or 0)
    payload["document_subtype"] = document_preview.get("document_subtype")
    payload["timesheet_needs_vision"] = bool(document_preview.get("needs_vision"))
    payload["timesheet_extraction_quality"] = document_preview.get("extraction_quality")
    payload["timesheet_page_index"] = document_preview.get("page_index")
    payload["timesheet_page_count"] = document_preview.get("page_count")
    _is_contract_preview = bool(document_preview.get("contract_subtype"))
    payload["order_direction"] = document_preview.get("direction")
    payload["order_bucket"] = None if _is_contract_preview else document_preview.get("bucket")
    payload["contract_subtype"] = document_preview.get("contract_subtype")
    payload["contract_signature_status"] = document_preview.get("signature_status")
    payload["contract_bucket"] = document_preview.get("bucket") if _is_contract_preview else None
    payload["parent_contract_hint"] = document_preview.get("parent_contract_hint") if _is_contract_preview else None
    payload["preview_cache_stale"] = preview_cache_stale
    existing_doc_id = str(payload.get("existing_document_id") or "").strip()
    if existing_doc_id:
        try:
            doc_uuid = UUID(existing_doc_id)
            doc = db.get(Document, doc_uuid)
            if doc and doc.deleted_at is None and doc.file_path and Path(doc.file_path).exists():
                payload["existing_document_file_available"] = True
                payload["is_broken"] = False
            inv = document_invoices.get_invoice_by_document_id(db, document_id=doc_uuid)
            if inv is not None:
                merged_prefill = dict(payload.get("invoice_prefill") or {})
                invoice_row_payload = {
                    "sender_name": inv.sender_name,
                    "sender_firstname": inv.sender_firstname,
                    "sender_company": inv.sender_company,
                    "sender_street": inv.sender_street,
                    "sender_hausnr": inv.sender_hausnr,
                    "sender_plz": inv.sender_plz,
                    "sender_city": inv.sender_city,
                    "sender_country": inv.sender_country,
                    "sender_email": inv.sender_email,
                    "recipient_name": inv.recipient_name,
                    "recipient_firstname": inv.recipient_firstname,
                    "recipient_company": inv.recipient_company,
                    "recipient_street": inv.recipient_street,
                    "recipient_hausnr": inv.recipient_hausnr,
                    "recipient_city": inv.recipient_city,
                    "recipient_plz": inv.recipient_plz,
                    "recipient_country": inv.recipient_country,
                    "invoice_nr": inv.invoice_nr,
                    "invoice_date": inv.invoice_date.isoformat() if inv.invoice_date else None,
                    "value_gross_euro": float(inv.value_gross_euro) if inv.value_gross_euro is not None else None,
                    "value_net_euro": float(inv.value_net_euro) if inv.value_net_euro is not None else None,
                    "value_vat_euro": float(inv.value_vat_euro) if inv.value_vat_euro is not None else None,
                    "value_vat_percent": float(inv.value_vat_percent) if inv.value_vat_percent is not None else None,
                    "value_gross_euro": float(inv.value_gross_euro) if inv.value_gross_euro is not None else None,
                    "tax_exchange": bool(inv.tax_exchange),
                }
                for key in INVOICE_PREFILL_FIELDS:
                    if not _has_prefill_value(merged_prefill.get(key)) and _has_prefill_value(invoice_row_payload.get(key)):
                        merged_prefill[key] = invoice_row_payload.get(key)
                if not _has_prefill_value(merged_prefill.get("value_vat_percent")) and _has_prefill_value(invoice_row_payload.get("value_vat_percent")):
                    merged_prefill["value_vat_percent"] = invoice_row_payload.get("value_vat_percent")
                payload["invoice_prefill"] = merged_prefill
                fillable_fields = [k for k in INVOICE_PREFILL_FIELDS if _has_prefill_value(merged_prefill.get(k))]
                payload["invoice_fillable_fields"] = fillable_fields
                payload["invoice_fillable_count"] = len(fillable_fields)
        except Exception:
            pass
    if not payload["existing_document_file_available"] and hash_file_path is not None:
        payload["existing_document_file_available"] = True
        payload["is_broken"] = False
        if not payload.get("existing_document_id") and hash_doc_id:
            payload["existing_document_id"] = hash_doc_id
    if local_file_exists and not payload["is_broken"]:
        payload["existing_document_file_available"] = True
    if not payload["required_missing"]:
        payload["required_missing"] = list(document_preview.get("required_missing") or [])
    if not payload["validation_flags"]:
        payload["validation_flags"] = list(document_preview.get("validation_flags") or [])
    _reconcile_attachment_invoice_prefill(payload, features=features, attachment=r)
    _apply_office_attachment_payload(payload, features=features, attachment=r)
    return payload


def _run_stage_background(run_id: UUID, top: int) -> None:
    db = SessionLocal()
    try:
        run_stage_ingestion_full(db, run_id=run_id, top=top)
    except Exception as exc:
        try:
            run = db.get(MailStageRun, run_id)
            if run is not None and run.status not in {"done", "cancelled"}:
                run.status = "failed"
                run.last_error = f"background_crash: {str(exc)[:1800]}"
                run.finished_at = datetime.now(timezone.utc)
                db.commit()
        except Exception:
            db.rollback()
    finally:
        db.close()


def _spawn_stage_background_workers(*, run_id: UUID, top: int, mailbox: str) -> None:
    del mailbox
    ingest_thread = threading.Thread(
        target=_run_stage_background,
        args=(run_id, int(top)),
        daemon=True,
        name=f"stage-ingest-{run_id}",
    )
    ingest_thread.start()


@router.post("/preflight", response_model=EmailStagePreflightResponse, summary="Check mailbox access")
def preflight(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStagePreflightResponse:
    del db
    mailbox = _default_mailbox()
    try:
        out = preflight_mailbox(mailbox)
    except GraphMailError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStagePreflightResponse(**out)


@router.get("/live-read-test", response_model=EmailStageLiveReadTestResponse, summary="Run live mailbox read-speed test")
def live_read_test(
    top: int = 25,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageLiveReadTestResponse:
    del db
    mailbox = _default_mailbox()
    try:
        out = run_mailbox_live_read_test(mailbox, top=max(1, min(int(top), 100)))
    except GraphMailError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStageLiveReadTestResponse(**out)


@router.post("/scan", response_model=EmailStageScanResponse, summary="Scan inbox for messages with attachments")
def scan(
    payload: EmailStageScanRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageScanResponse:
    mailbox = _default_mailbox()
    try:
        out = scan_mailbox_stage1(db, mailbox=mailbox, folder=payload.folder, top=payload.top)
    except GraphMailError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStageScanResponse(**out)


@router.post("/runs/start", response_model=EmailStageRunRead, summary="Start async full-ingestion run")
def start_run(
    payload: EmailStageRunStartRequest,
    bg: BackgroundTasks,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunRead:
    del bg
    mailbox = _default_mailbox()
    cancel_running_runs(db, mailbox=mailbox, stale_only=True, reason="stale_no_progress")
    still_running = list_running_runs(db, mailbox=mailbox)
    if still_running:
        raise HTTPException(
            status_code=409,
            detail="Es läuft bereits ein Stage-Run. Bitte zuerst 'hängende Runs beenden' oder den aktiven Run pausieren/abbrechen.",
        )
    if payload.reset_stage:
        reset_staged_items_for_mailbox(db, mailbox=mailbox)
    run = create_stage_run(db, mailbox=mailbox, mode=payload.mode)
    run = update_run_status(db, run_id=run.id, status="running")
    _spawn_stage_background_workers(run_id=run.id, top=int(payload.top), mailbox=mailbox)
    return EmailStageRunRead.model_validate(run)


@router.get("/runs/active", response_model=EmailStageRunRead, summary="Get active running run")
def active_run(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunRead:
    mailbox = _default_mailbox()
    run = get_latest_running_run(db, mailbox=mailbox)
    if run is None:
        raise HTTPException(status_code=404, detail="No active run")
    return EmailStageRunRead.model_validate(run)


@router.get("/runs/{run_id}", response_model=EmailStageRunRead, summary="Get run status")
def run_status(
    run_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunRead:
    try:
        run = get_stage_run(db, run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return EmailStageRunRead.model_validate(run)


@router.get("/runs/{run_id}/progress", response_model=EmailStageRunProgressResponse, summary="Get detailed async run progress")
def run_progress(
    run_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunProgressResponse:
    try:
        payload = build_run_progress(db, run_id=run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return EmailStageRunProgressResponse(**payload)


@router.get("/runs/{run_id}/live-log", response_model=EmailStageRunLiveLogResponse, summary="Get per-mail live reader log")
def run_live_log(
    run_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunLiveLogResponse:
    try:
        get_stage_run(db, run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    payload = build_run_live_log(run_id=run_id)
    return EmailStageRunLiveLogResponse(**payload)


@router.post("/runs/{run_id}/pause", response_model=EmailStageRunRead, summary="Pause run")
def pause_run(
    run_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunRead:
    try:
        run = update_run_status(db, run_id=run_id, status="paused")
    except ValueError as exc:
        detail = str(exc)
        if detail.startswith("invoice_validation_error::"):
            field_blob = detail.split("::", 1)[1]
            try:
                field_errors = json.loads(field_blob)
            except Exception:
                field_errors = {"_error": "invalid_validation_payload"}
            raise HTTPException(status_code=400, detail={"code": "invoice_validation_error", "fields": field_errors}) from exc
        raise HTTPException(status_code=400, detail=detail) from exc
    return EmailStageRunRead.model_validate(run)


@router.post("/runs/{run_id}/resume", response_model=EmailStageRunRead, summary="Resume run")
def resume_run(
    run_id: UUID,
    bg: BackgroundTasks,
    top: int = 50,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunRead:
    del bg
    try:
        run = update_run_status(db, run_id=run_id, status="running")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _spawn_stage_background_workers(
        run_id=run.id,
        top=int(max(1, min(top, 50))),
        mailbox=run.mailbox,
    )
    return EmailStageRunRead.model_validate(run)


@router.post("/runs/{run_id}/cancel", response_model=EmailStageRunRead, summary="Cancel run")
def cancel_run(
    run_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageRunRead:
    try:
        run = update_run_status(db, run_id=run_id, status="cancelled")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStageRunRead.model_validate(run)


@router.post("/runs/cancel-running", response_model=EmailStageCancelRunningRunsResponse, summary="Cancel running stage runs (optionally stale-only)")
def cancel_running(
    payload: EmailStageCancelRunningRunsRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageCancelRunningRunsResponse:
    mailbox = _default_mailbox()
    out = cancel_running_runs(
        db,
        mailbox=mailbox,
        stale_only=payload.stale_only,
        stale_after_seconds=payload.stale_after_seconds or 90,
        reason="stale_no_progress" if payload.stale_only else "manual_bulk_cancel",
    )
    return EmailStageCancelRunningRunsResponse(**out)


@router.get("/items", response_model=EmailStageListResponse, summary="List staged emails")
def list_items(
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    source_folder_id: str | None = None,
    run_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageListResponse:
    from app.services.mail_stage_matching_contract import compose_matching_reasons_for_api
    from app.services.matchers.email_bool import build_mail_matching_preview

    rows = list_stage_items(
        db,
        q=q,
        classification_type=classification_type,
        entity_kind=entity_kind,
        source_folder_id=source_folder_id,
        run_id=run_id,
        limit=max(1, min(limit, 50)),
        offset=offset,
    )
    from app.services.matchers.email_bool import reapply_missing_prematch_contact_if_exact_email
    from app.services.iasp_exclude import detect_iasp_related as _detect_iasp_related_api
    from app.services.iasp_exclude import detect_iasp_mandant_invoice as _detect_iasp_mandant_invoice_api

    items_out = []
    for r in rows:
        validated = EmailStageItemRead.model_validate(r)
        _att_rows = list_stage_attachments(db, item_id=r.id)
        _att_fnames = [a.attachment_name for a in _att_rows if getattr(a, "attachment_name", None)]
        _att_doc_text = "\n".join(
            _t for a in _att_rows
            for _t in [
                (str(a.ocr_text).strip() if a.ocr_text else ""),
                ((a.extracted_features or {}).get("invoices_text_original") or "").strip(),
            ]
            if _t
        ) or None
        _iasp_flag = _detect_iasp_related_api(
            r.subject, r.body_text or r.body_preview,
            attachment_filenames=_att_fnames,
            document_text=_att_doc_text,
        )
        if _iasp_flag:
            _mandant_inv = _detect_iasp_mandant_invoice_api(
                r.subject, r.body_text or r.body_preview,
                document_text=_att_doc_text,
            )
            validated = validated.model_copy(update={
                "iasp_related": True,
                "iasp_mandant_invoice": _mandant_inv,
            })
        # Enrich matching_reasons with flattened entscheidung keys so the
        # frontend reconnect fallback can read prematch_contact_id / prematch_contact_label
        # at the top level (same structure as the live-log and item-detail endpoints).
        try:
            mail_preview = build_mail_matching_preview(db, item=r)
            # Repair-on-read: if the entity is known but contact is absent, run
            # reapply (which now includes single-contact fallback) and rebuild preview.
            if not (mail_preview or {}).get("prematch_contact_id") and r.prematch_entity_id:
                try:
                    changed = reapply_missing_prematch_contact_if_exact_email(db, r)
                    if changed:
                        db.flush()
                        mail_preview = build_mail_matching_preview(db, item=r)
                except Exception:
                    pass
            flat_reasons = compose_matching_reasons_for_api(
                db, item=r, mail_preview=mail_preview
            )
            validated = validated.model_copy(update={
                "matching_reasons": flat_reasons,
                "mail_matching_preview": mail_preview,
            })
        except Exception:
            pass
        items_out.append(validated)
    return EmailStageListResponse(total=len(rows), items=items_out)


@router.get("/archive", response_model=MailArchiveListResponse, summary="List archived/committed emails")
def list_archive(
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    processing_state: str | None = None,
    run_id: UUID | None = None,
    limit: int = 200,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MailArchiveListResponse:
    rows = list_mail_archive(
        db,
        q=q,
        classification_type=classification_type,
        entity_kind=entity_kind,
        processing_state=processing_state,
        run_id=run_id,
        limit=limit,
    )
    return MailArchiveListResponse(total=len(rows), items=[MailArchiveItemRead.model_validate(r) for r in rows])


@router.get("/mailbox/folders", response_model=MailboxFolderListResponse, summary="List mailbox folders for classified view")
def mailbox_folders(
    mailbox: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MailboxFolderListResponse:
    target_mailbox = (mailbox or _default_mailbox()).strip()
    rows = list_mailbox_folders(db, mailbox=target_mailbox)
    return MailboxFolderListResponse(total=len(rows), items=[MailboxFolderRead.model_validate(r) for r in rows])


@router.get("/graph-preview/message-attachments", summary="Graph fallback: list attachments for a message_id (not in stage)")
def graph_preview_message_attachments(
    message_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict]:
    """Fetch attachment metadata directly from MS Graph for a message that is not (or no longer)
    in the stage DB.  Used as fallback when the stage item is not found.  Read-only — no DB writes."""
    from app.models.mail_stage import MailStageRun
    from app.services.graph_mail import GraphMailClient

    run = db.execute(
        select(MailStageRun).order_by(MailStageRun.created_at.desc()).limit(1)
    ).scalar_one_or_none()
    mailbox = str(run.mailbox).strip() if run and run.mailbox else None
    if not mailbox:
        raise HTTPException(status_code=503, detail="mailbox_not_configured")
    try:
        client = GraphMailClient()
        msg = client.get_message(mailbox, message_id)
        attachments = client.list_attachments(mailbox, message_id)
    except Exception as exc:
        logger.warning("graph_preview_message_attachments_failed message_id=%s err=%s", message_id, exc)
        raise HTTPException(status_code=404, detail=f"graph_message_not_found:{exc}") from exc

    from app.services.email_stage import _is_attachment_noise

    result = []
    for att in attachments:
        if att.is_inline:
            continue
        if _is_attachment_noise(att.name or "", att.content_type or "", att.size or 0):
            continue
        result.append({
            "id": att.id,
            "name": att.name,
            "mime_type": att.content_type,
            "size_bytes": att.size,
            "is_inline": att.is_inline,
            "source": "graph_preview",
        })
    return result


@router.get("/mailbox/messages", response_model=MailboxMessageListResponse, summary="List mailbox messages")
def mailbox_messages(
    mailbox: str | None = None,
    folder_id: str | None = None,
    q: str | None = None,
    classification_type: str | None = None,
    mail_type_code: str | None = None,
    attachment_classification_code: str | None = None,
    entity_kind: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    has_attachments: bool | None = None,
    limit: int = 200,
    offset: int = 0,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MailboxMessageListResponse:
    target_mailbox = (mailbox or _default_mailbox()).strip()
    filter_kwargs = {
        "mailbox": target_mailbox,
        "folder_id": folder_id,
        "q": q,
        "classification_type": classification_type,
        "mail_type_code": mail_type_code,
        "attachment_classification_code": attachment_classification_code,
        "entity_kind": entity_kind,
        "date_from": date_from,
        "date_to": date_to,
        "has_attachments": has_attachments,
    }
    total = count_mailbox_messages(db, **filter_kwargs)
    rows = list_mailbox_messages(
        db,
        **filter_kwargs,
        limit=limit,
        offset=offset,
    )
    return MailboxMessageListResponse(total=total, items=[MailboxMessageRead.model_validate(r) for r in rows])


@router.get("/mailbox/messages/{email_id}", response_model=MailboxMessageDetailRead, summary="Get mailbox message detail")
def mailbox_message_detail(
    email_id: UUID,
    mailbox: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MailboxMessageDetailRead:
    _ = mailbox
    try:
        payload = build_mailbox_message_detail_response(db, email_id=email_id, mailbox=mailbox)
        return MailboxMessageDetailRead.model_validate(payload)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=f"mailbox_message_detail_invalid:{exc}") from exc


@router.get("/mailbox/messages/{email_id}/attachments/{attachment_id}/file", summary="Download mailbox attachment")
def mailbox_attachment_file(
    email_id: UUID,
    attachment_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user_from_bearer_or_query),
) -> FileResponse:
    try:
        file_path, filename, mime_type = resolve_mailbox_attachment_file(
            db,
            email_id=email_id,
            attachment_id=attachment_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    media_type = mime_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
    if not media_type or media_type == "application/octet-stream":
        guessed = mimetypes.guess_type(str(filename))[0]
        if guessed:
            media_type = guessed
        elif str(filename or "").lower().endswith(".pdf"):
            media_type = "application/pdf"
    inline_headers: dict[str, str] | None = None
    if media_type == "application/pdf":
        safe_name = str(filename or "document.pdf").replace('"', "")
        inline_headers = {"Content-Disposition": f'inline; filename="{safe_name}"'}
    return FileResponse(path=file_path, media_type=media_type, filename=filename, headers=inline_headers)


@router.post("/mailbox/compose/upload", response_model=MailboxComposeUploadResponse, summary="Upload compose attachment")
async def mailbox_compose_upload(
    file: UploadFile = File(...),
    _: User = Depends(get_current_user),
) -> MailboxComposeUploadResponse:
    payload = await file.read()
    try:
        meta = store_mailbox_compose_upload(
            filename=file.filename or "attachment.bin",
            payload=payload,
            mime_type=file.content_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return MailboxComposeUploadResponse.model_validate(meta)


@router.post("/mailbox/send", response_model=MailboxSendResponse, summary="Send new mailbox message")
def mailbox_send(
    payload: MailboxSendRequest,
    mailbox: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MailboxSendResponse:
    target_mailbox = (mailbox or _default_mailbox()).strip()
    try:
        result = send_mailbox_message(
            db,
            mailbox=target_mailbox,
            to=payload.to,
            cc=payload.cc,
            bcc=payload.bcc,
            subject=payload.subject,
            body_text=payload.body_text,
            body_html=payload.body_html,
            document_type_code=payload.document_type_code,
            entity_kind=payload.entity_kind,
            attachment_upload_ids=payload.attachment_upload_ids,
        )
    except GraphMailError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return MailboxSendResponse.model_validate(result)


@router.post("/mailbox/messages/{email_id}/reply", response_model=MailboxReplyResponse, summary="Reply to mailbox message")
def mailbox_reply(
    email_id: UUID,
    payload: MailboxReplyRequest,
    mailbox: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MailboxReplyResponse:
    target_mailbox = (mailbox or _default_mailbox()).strip()
    try:
        result = reply_mailbox_message(
            db,
            email_id=email_id,
            mailbox=target_mailbox,
            body_text=payload.body_text,
            body_html=payload.body_html,
            document_type_code=payload.document_type_code,
            attachment_upload_ids=payload.attachment_upload_ids,
        )
    except GraphMailError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return MailboxReplyResponse.model_validate(result)


@router.get("/mailbox/threads", response_model=MailboxThreadListResponse, summary="List mailbox threads")
def mailbox_threads(
    mailbox: str | None = None,
    folder_id: str | None = None,
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    limit: int = 200,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MailboxThreadListResponse:
    target_mailbox = (mailbox or _default_mailbox()).strip()
    rows = list_mailbox_threads(
        db,
        mailbox=target_mailbox,
        folder_id=folder_id,
        q=q,
        classification_type=classification_type,
        entity_kind=entity_kind,
        limit=limit,
    )
    return MailboxThreadListResponse(total=len(rows), items=[MailboxThreadRead.model_validate(r) for r in rows])


@router.get("/mailbox/threads/{thread_key}", response_model=MailboxThreadDetailResponse, summary="Get mailbox thread detail")
def mailbox_thread_detail(
    thread_key: str,
    mailbox: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MailboxThreadDetailResponse:
    target_mailbox = (mailbox or _default_mailbox()).strip()
    try:
        thread, messages = get_mailbox_thread_detail(db, thread_key=thread_key, mailbox=target_mailbox)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return MailboxThreadDetailResponse(
        thread=MailboxThreadRead.model_validate(thread),
        messages=[MailboxMessageRead.model_validate(r) for r in messages],
    )


@router.patch("/items/{item_id}", response_model=EmailStageItemRead, summary="Edit prematching/classification")
def patch_item(
    item_id: UUID,
    payload: EmailStageItemPatchRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageItemRead:
    try:
        row = update_stage_item(db, item_id=item_id, patch=payload.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStageItemRead.model_validate(row)


@router.post("/items/{item_id}/iasp-exclude", summary="Exclude an IASP-related mail from the management system")
def iasp_exclude_item(
    item_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    """Adds the mail to the persistent IASP exclude list (hidden JSON store),
    hard-deletes the stage runtime rows and mail_to_classify queue row, and
    does NOT create a documents_emails row — so the mail stays invisible and
    is suppressed on every future re-scan.
    """
    item = db.get(MailStageItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Stage item not found")
    _iasp_add_exclusion(
        mailbox=item.mailbox,
        message_id_o365=item.message_id,
        internet_message_id=item.internet_message_id,
        subject=item.subject,
        sender_email=item.sender_email,
        reason="manual_iasp_checkbox",
    )
    # Purge queue row (same as commit path, but no documents_emails write).
    _cleanup_mail_to_classify_on_commit(db, mailbox=item.mailbox, message_id=item.message_id)
    # Hard-delete stage runtime rows.
    _hard_delete_stage_runtime_data(db, item_id=item.id)
    db.commit()
    return {"ok": True, "excluded_message_id": item.message_id}


@router.post("/items/iasp-exclude-batch", summary="Batch-exclude IASP-marked mails")
def iasp_exclude_batch(
    payload: dict,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    """Batch-exclude multiple IASP mails. Each item is added to the persistent
    IASP exclude list and its stage runtime rows + queue row are hard-deleted.
    """
    item_ids = payload.get("item_ids") or []
    excluded = 0
    errors: list[str] = []
    for raw_id in item_ids:
        try:
            item = db.get(MailStageItem, UUID(str(raw_id)))
        except (ValueError, TypeError):
            errors.append(f"invalid_id:{raw_id}")
            continue
        if item is None:
            continue
        _iasp_add_exclusion(
            mailbox=item.mailbox,
            message_id_o365=item.message_id,
            internet_message_id=item.internet_message_id,
            subject=item.subject,
            sender_email=item.sender_email,
            reason="batch_iasp_exclude",
        )
        _cleanup_mail_to_classify_on_commit(db, mailbox=item.mailbox, message_id=item.message_id)
        _hard_delete_stage_runtime_data(db, item_id=item.id)
        excluded += 1
    db.commit()
    result: dict = {"ok": True, "excluded_count": excluded}
    if errors:
        result["errors"] = errors
    return result


@router.patch("/attachments/{attachment_id}", response_model=EmailStageAttachmentRead, summary="Patch staged attachment flags")
def patch_attachment(
    attachment_id: UUID,
    payload: EmailStageAttachmentPatchRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageAttachmentRead:
    try:
        row = update_stage_attachment(
            db,
            attachment_id=attachment_id,
            patch=payload.model_dump(exclude_unset=True),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStageAttachmentRead.model_validate(row)


@router.get(
    "/items/{item_id}/classification-bundle",
    summary="Classification DTO bundle (email + documents + invoices + certificates)",
)
def classification_bundle(
    item_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    """Returns the split DTO bundle for a single MailStageItem.

    See ``mailstage-master-konsolidiert`` Sprint 3 (DTO split). The endpoint
    is additive; existing routes remain unchanged.
    """
    from app.services.email_stage_dto_adapter import build_classification_bundle

    item = db.execute(
        select(MailStageItem).where(
            MailStageItem.id == item_id,
            MailStageItem.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Stage item not found")
    from app.services.matchers.email_bool import ensure_item_matching_context, recompute_item_matching

    ensure_item_matching_context(db, item, persist=True)
    attachments = list_stage_attachments(db, item_id=item_id)
    if not attachments and str(item.matching_status or "") != "matched":
        from app.services.mail_stage_matching_contract import read_legacy_flat

        reasons = read_legacy_flat(item)
        if not reasons.get("manual_override"):
            recompute_item_matching(db, item)
    db.commit()
    db.refresh(item)
    attachments = list_stage_attachments(db, item_id=item_id)
    bundle = build_classification_bundle(db, item=item, attachments=attachments)
    payload = bundle.model_dump(mode="json")
    from app.services.mail_stage_matching_contract import compose_matching_reasons_for_api
    from app.services.matchers.email_bool import build_mail_matching_preview

    mail_preview = build_mail_matching_preview(db, item=item)
    payload["matching_reasons"] = compose_matching_reasons_for_api(
        db,
        item=item,
        mail_preview=mail_preview,
        attachments=attachments,
    )
    from app.services.mail_stage_matching import build_attachment_matching_preview

    payload["mail_matching_preview"] = mail_preview
    payload["attachment_matching_previews"] = [
        build_attachment_matching_preview(db, item=item, attachment=att) for att in attachments
    ]
    return payload


@router.get("/items/{item_id}/attachments", response_model=list[EmailStageAttachmentRead], summary="List staged attachments")
def list_attachments(
    item_id: UUID,
    lite: bool = True,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[EmailStageAttachmentRead]:
    item = db.execute(
        select(MailStageItem).where(
            MailStageItem.id == item_id,
            MailStageItem.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Stage item not found")
    rows = list_stage_attachments(db, item_id=item_id)
    out: list[EmailStageAttachmentRead] = []
    for r in rows:
        try:
            payload = _build_stage_attachment_list_payload(db, item=item, attachment=r, lite=lite)
        except Exception as exc:
            logger.exception(
                "stage_attachment_list_enrich_failed item_id=%s attachment_id=%s err=%s",
                item_id,
                r.id,
                exc,
            )
            payload = _minimal_stage_attachment_payload(r, enrich_error=type(exc).__name__)
        out.append(EmailStageAttachmentRead(**payload))
    return out


@router.get("/items/{item_id}/research", response_model=EmailStageResearchResponse, summary="Cross research for stage item")
def cross_research(
    item_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageResearchResponse:
    try:
        payload = build_stage_item_research(db, item_id=item_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return EmailStageResearchResponse(**payload)


@router.get("/items/{item_id}/actions/events", response_model=list[EmailStageActionEventRead], summary="Action audit trail")
def action_events(
    item_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[EmailStageActionEventRead]:
    rows = list_stage_action_events(db, item_id=item_id)
    return [EmailStageActionEventRead.model_validate(r) for r in rows]


@router.post("/items/{item_id}/actions", response_model=EmailStageActionResponse, summary="Apply takeover action")
def apply_action(
    item_id: UUID,
    payload: EmailStageActionRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageActionResponse:
    try:
        item, event = apply_stage_item_action(
            db,
            item_id=item_id,
            action_type=payload.action_type,
            payload=payload.payload,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStageActionResponse(
        ok=True,
        item=EmailStageItemRead.model_validate(item),
        event=EmailStageActionEventRead.model_validate(event),
    )


@router.post("/items/{item_id}/confirm", response_model=EmailStageActionResponse, summary="One-click confirm staged item")
def confirm_item(
    item_id: UUID,
    payload: EmailStageConfirmRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageActionResponse:
    try:
        item, event = confirm_stage_item(
            db,
            item_id=item_id,
            only_ready=payload.only_ready,
            min_matching_score=payload.min_matching_score,
            allow_manual_without_ocr=payload.allow_manual_without_ocr,
        )
    except ValueError as exc:
        code = str(exc)
        detail: dict[str, str | list[str]] = {"code": code}
        if code == "confirm_path_disabled_use_commit_batch":
            detail["message"] = "Bestätigen ist deaktiviert. Nutze den expliziten Batch-Commit."
            raise HTTPException(status_code=409, detail=detail) from exc
        if code.startswith("classification_required_fields_missing:"):
            missing = [x for x in code.split(":", 1)[1].split(",") if x]
            detail["message"] = "Pflichtfelder fehlen fuer die Klassifizierung."
            detail["missing_fields"] = missing
        elif code.startswith("classification_validation_flags:"):
            flags = [x for x in code.split(":", 1)[1].split(",") if x]
            detail["message"] = "Klassifizierung enthaelt Validierungswarnungen."
            detail["validation_flags"] = flags
        elif code == "ocr_not_ready":
            detail["message"] = "OCR ist noch nicht abgeschlossen."
        elif code == "prematch_entity_missing":
            detail["message"] = "Kein Entity-Match ausgewaehlt."
        elif code == "classification_not_ready":
            detail["message"] = "Dokumenttyp ist noch nicht commit-bereit."
        elif code.startswith("matching_score_below_threshold"):
            detail["message"] = "Matching-Score liegt unter dem geforderten Schwellwert."
            payload = code.split(":", 1)[1] if ":" in code else ""
            parts = dict(
                p.split("=", 1)
                for p in payload.split(",")
                if "=" in p
            )
            actual_raw = parts.get("actual")
            required_raw = parts.get("required")
            try:
                if actual_raw is not None:
                    detail["actual_score"] = float(actual_raw)
                if required_raw is not None:
                    detail["required_score"] = float(required_raw)
            except ValueError:
                pass
        elif code == "item_not_staged":
            detail["message"] = "Eintrag ist nicht mehr im Stage-Status."
        else:
            detail["message"] = code
        raise HTTPException(status_code=400, detail=detail) from exc
    return EmailStageActionResponse(
        ok=True,
        item=EmailStageItemRead.model_validate(item),
        event=EmailStageActionEventRead.model_validate(event),
    )


@router.post("/items/confirm-batch", response_model=EmailStageBatchConfirmResponse, summary="Confirm selected stage items in small batches")
def confirm_batch(
    payload: EmailStageBatchConfirmRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageBatchConfirmResponse:
    try:
        out = batch_confirm_stage_items(
            db,
            item_ids=payload.item_ids,
            batch_size=payload.batch_size,
            only_ready=payload.only_ready,
            min_matching_score=payload.min_matching_score,
            allow_manual_without_ocr=payload.allow_manual_without_ocr,
        )
    except ValueError as exc:
        code = str(exc)
        if code == "confirm_path_disabled_use_commit_batch":
            raise HTTPException(
                status_code=409,
                detail={"code": code, "message": "Bestätigen ist deaktiviert. Nutze den expliziten Batch-Commit."},
            ) from exc
        raise HTTPException(status_code=400, detail=code) from exc
    return EmailStageBatchConfirmResponse(ok=True, **out)


@router.post("/items/commit-batch", response_model=EmailStageBatchCommitResponse, summary="Commit stage items in small batches")
def commit_batch(
    payload: EmailStageBatchCommitRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageBatchCommitResponse:
    from app.forms.orchestrator import execute_commit_batch

    out = execute_commit_batch(
        db,
        item_ids=[str(i) for i in payload.item_ids],
        enrichments_approved_by_item=payload.enrichments_approved_by_item,
    )
    return EmailStageBatchCommitResponse(ok=True, **out)


@router.post("/invoices/merge", response_model=EmailStageManualMergeResponse, summary="Manually merge committed invoice PDFs")
def manual_merge_invoices(
    payload: EmailStageManualMergeRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageManualMergeResponse:
    out = merge_invoice_documents_manual(
        db,
        document_ids=payload.document_ids,
        primary_document_id=payload.primary_document_id,
    )
    return EmailStageManualMergeResponse(ok=True, **out)


@router.post("/attachments/enrich", summary="Run pending OCR/feature enrichment for active run")
def run_attachment_enrichment(
    run_id: UUID,
    limit: int = 500,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    run = db.get(MailStageRun, run_id)
    if not run or run.status not in {"running", "paused"}:
        raise HTTPException(status_code=400, detail="run_not_active")
    return process_pending_attachment_enrichment(
        db,
        mailbox=run.mailbox,
        run_id=run_id,
        limit=limit,
    )


@router.post("/attachments/{attachment_id}/analyze", response_model=EmailStageAttachmentAnalyzeResponse, summary="Analyze single attachment (OCR/translation/hints)")
def analyze_attachment(
    attachment_id: UUID,
    payload: EmailStageAttachmentAnalyzeRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageAttachmentAnalyzeResponse:
    try:
        out = analyze_stage_attachment(
            db,
            attachment_id=attachment_id,
            force=payload.force,
            force_vision=payload.force_vision,
        )
    except ValueError as exc:
        if str(exc) == "analysis_lock_busy":
            raise HTTPException(status_code=409, detail="analysis_lock_busy") from exc
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStageAttachmentAnalyzeResponse(**out)


@router.post(
    "/attachments/{attachment_id}/split-pages",
    response_model=EmailStageSplitPagesResponse,
    summary="Split a multi-page PDF attachment into one entry per page (manual action)",
)
def split_attachment_pages(
    attachment_id: UUID,
    payload: EmailStageSplitPagesRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageSplitPagesResponse:
    try:
        result = split_stage_attachment_pages(
            db,
            attachment_id=attachment_id,
            document_type_code=payload.document_type_code or None,
        )
    except ValueError as exc:
        detail = str(exc)
        status = 400
        if detail == "Attachment not found":
            status = 404
        raise HTTPException(status_code=status, detail=detail) from exc
    return EmailStageSplitPagesResponse(**result)


@router.post(
    "/attachments/{attachment_id}/prefill",
    response_model=EmailStageAttachmentPrefillResponse,
    summary="Prefill attachment form fields via HeuristicEngine",
)
def prefill_attachment(
    attachment_id: UUID,
    payload: EmailStageAttachmentPrefillRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageAttachmentPrefillResponse:
    try:
        out = prefill_stage_attachment(
            db,
            attachment_id=attachment_id,
            document_type_code=payload.document_type_code,
            entity_kind=payload.entity_kind,
            prematch_entity_id=payload.prematch_entity_id,
            prematch_label=payload.prematch_label,
            prematch_contact_id=str(payload.prematch_contact_id) if payload.prematch_contact_id else None,
            mail_classification=payload.mail_classification,
            user_fields=payload.fields,
            force_refresh=payload.force_refresh,
        )
    except ValueError as exc:
        if str(exc) == "Attachment not found":
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return EmailStageAttachmentPrefillResponse(**out)


@router.post(
    "/committed/{target_id}/prefill",
    response_model=EmailStageAttachmentPrefillResponse,
    summary="Prefill committed document (same engine as Stage-1 expand)",
)
def prefill_committed_document(
    target_id: UUID,
    payload: EmailStageCommittedPrefillRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageAttachmentPrefillResponse:
    from app.services.document_preview_engine import DocumentPreviewRequest, preview_result_to_stage_response, run_document_preview

    try:
        result = run_document_preview(
            db,
            DocumentPreviewRequest(
                scope="committed-document",
                target_id=target_id,
                document_type_code=payload.document_type_code,
                entity_kind=payload.entity_kind,
                prematch_entity_id=str(payload.prematch_entity_id) if payload.prematch_entity_id else None,
                prematch_label=payload.prematch_label,
                prematch_contact_id=str(payload.prematch_contact_id) if payload.prematch_contact_id else None,
                mail_classification=payload.mail_classification,
                user_fields=dict(payload.fields or {}),
                allow_llm_fallback=False,
            ),
        )
    except ValueError as exc:
        if str(exc) == "committed_target_not_found":
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    out = preview_result_to_stage_response(target_id, result)
    db.commit()
    return EmailStageAttachmentPrefillResponse(**out)


@router.post("/reclassification/run", response_model=EmailStageBulkReclassificationResponse, summary="Run bulk OCR+reclassification for stage attachments")
def run_reclassification(
    payload: EmailStageBulkReclassificationRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageBulkReclassificationResponse:
    try:
        out = run_bulk_reclassification(
            db,
            limit=payload.limit,
            only_staged=payload.only_staged,
            full_scan=payload.full_scan,
        )
    except ValueError as exc:
        if str(exc) == "analysis_lock_busy":
            raise HTTPException(status_code=409, detail="analysis_lock_busy") from exc
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EmailStageBulkReclassificationResponse(**out)


@router.post("/reset-soft", response_model=EmailStageSoftResetResponse, summary="Soft reset staged/archive items for full reclassification")
def reset_soft(
    payload: EmailStageSoftResetRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageSoftResetResponse:
    out = soft_reset_stage_items(
        db,
        include_archived=payload.include_archived,
        requeue_ocr_failed=payload.requeue_ocr_failed,
    )
    return EmailStageSoftResetResponse(**out)


@router.get("/tracking", response_model=EmailStageTrackingResponse, summary="Tracking counters for stage diagnostics")
def tracking(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageTrackingResponse:
    return EmailStageTrackingResponse(**build_stage_tracking(db))


@router.post("/attachments/repair-missing", response_model=EmailStageAttachmentRepairResponse, summary="Repair stage items with missing attachment rows")
def repair_missing_attachments(
    payload: EmailStageAttachmentRepairRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageAttachmentRepairResponse:
    out = repair_stage_items_missing_attachments(
        db,
        mailbox=_default_mailbox(),
        limit=payload.limit,
    )
    return EmailStageAttachmentRepairResponse(ok=True, **out)


@router.get("/cron/state", response_model=EmailStageCronStateRead, summary="Get cron/delta state")
def cron_state(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageCronStateRead:
    row = get_cron_state(db, mailbox=_default_mailbox())
    return EmailStageCronStateRead(
        mailbox=row.mailbox,
        cron_enabled=row.cron_enabled,
        cron_interval_minutes=row.cron_interval_minutes,
        next_run_at=row.next_run_at,
        last_seen_received_at=row.last_seen_received_at,
        last_run_started_at=row.last_run_started_at,
        last_run_finished_at=row.last_run_finished_at,
        last_run_status=row.last_run_status,
        last_run_error=row.last_run_error,
    )


@router.patch("/cron/state", response_model=EmailStageCronStateRead, summary="Patch cron/delta state")
def patch_cron(
    payload: EmailStageCronStatePatchRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageCronStateRead:
    row = patch_cron_state(
        db,
        mailbox=_default_mailbox(),
        cron_enabled=payload.cron_enabled,
        cron_interval_minutes=payload.cron_interval_minutes,
        next_run_at=payload.next_run_at,
    )
    return EmailStageCronStateRead(
        mailbox=row.mailbox,
        cron_enabled=row.cron_enabled,
        cron_interval_minutes=row.cron_interval_minutes,
        next_run_at=row.next_run_at,
        last_seen_received_at=row.last_seen_received_at,
        last_run_started_at=row.last_run_started_at,
        last_run_finished_at=row.last_run_finished_at,
        last_run_status=row.last_run_status,
        last_run_error=row.last_run_error,
    )


@router.get("/kpis", response_model=EmailStageKpiResponse, summary="Stage matching KPIs")
def kpis(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageKpiResponse:
    return EmailStageKpiResponse(**build_stage_kpis(db))


@router.get("/attachments/{attachment_id}/file", summary="Download/preview staged attachment")
def attachment_file(
    attachment_id: UUID,
    variant: str | None = Query(default=None, max_length=16),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user_from_bearer_or_query),
) -> FileResponse:
    ensure_mail_stage_attachments_schema(db)
    row = ensure_stage_attachment_file_available(db, attachment_id=attachment_id)
    if not row:
        raise HTTPException(status_code=404, detail="Attachment not found")
    features = dict(row.extracted_features or {})
    variant_norm = str(variant or "").strip().lower()
    preview_raw = features.get("preview_pdf_path")
    preview_path = Path(str(preview_raw)) if preview_raw else None
    use_preview = (
        variant_norm in {"", "preview", "pdf"}
        and preview_path is not None
        and preview_path.exists()
        and (
            is_office_document(mime_type=row.mime_type, filename=row.attachment_name)
            or is_raster_image_document(mime_type=row.mime_type, filename=row.attachment_name)
        )
    )
    use_source = variant_norm in {"source", "original", "doc"}

    if use_source:
        file_path = Path(row.storage_path)
        media_type = row.mime_type or mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        filename = row.attachment_name
    elif use_preview:
        file_path = preview_path
        media_type = "application/pdf"
        filename = f"{Path(row.attachment_name or 'document').stem}.pdf"
    else:
        file_path = Path(row.storage_path)
        media_type = row.mime_type or mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        filename = row.attachment_name

    if not file_path.exists():
        hash_file_path, hash_doc_id = _resolve_local_file_by_hash(db, file_hash=row.file_hash)
        if hash_file_path is not None and hash_file_path.exists() and not use_preview:
            file_path = hash_file_path
            row.storage_path = str(hash_file_path)
            if hash_doc_id:
                row.existing_document_id = hash_doc_id
                row.is_duplicate = True
            db.commit()
        else:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "stage_attachment_file_missing",
                    "message": "Attachment file not available locally and could not be restored.",
                },
            )
    # MIME repair: Graph frequently delivers PDFs as application/octet-stream, which makes the
    # browser preview fail. Recover the real media type from the filename so the iframe renders.
    if not media_type or media_type == "application/octet-stream":
        guessed = mimetypes.guess_type(str(filename or file_path.name))[0]
        if guessed:
            media_type = guessed
        elif str(filename or "").lower().endswith(".pdf"):
            media_type = "application/pdf"
    inline_headers: dict[str, str] | None = None
    if media_type == "application/pdf":
        safe_name = str(filename or "document.pdf").replace('"', "")
        inline_headers = {"Content-Disposition": f'inline; filename="{safe_name}"'}
    return FileResponse(path=file_path, media_type=media_type, filename=filename, headers=inline_headers)


@router.get("/attachments/{attachment_id}/spreadsheet-preview", summary="Read-only spreadsheet preview for staged attachment")
def attachment_spreadsheet_preview(
    attachment_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    from app.services.spreadsheet_preview import build_spreadsheet_preview

    ensure_mail_stage_attachments_schema(db)
    row = ensure_stage_attachment_file_available(db, attachment_id=attachment_id)
    if not row:
        raise HTTPException(status_code=404, detail="Attachment not found")
    file_path = Path(str(row.storage_path or ""))
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Attachment file not found")
    name_low = (row.attachment_name or file_path.name).lower()
    if not name_low.endswith((".xls", ".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="Attachment is not a spreadsheet")
    try:
        return build_spreadsheet_preview(file_path)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put("/attachments/{attachment_id}/invoice-attachment", summary="Upsert invoice attachment metadata for staged attachment")
def upsert_attachment_invoice_attachment(
    attachment_id: UUID,
    payload: dict,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    try:
        return upsert_invoice_attachment_for_stage_attachment(
            db,
            attachment_id=attachment_id,
            payload=payload or {},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/attachments/{attachment_id}/invoice", summary="Upsert invoice metadata for staged attachment")
def upsert_attachment_invoice(
    attachment_id: UUID,
    payload: dict,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    try:
        return upsert_invoice_for_stage_attachment(
            db,
            attachment_id=attachment_id,
            payload=payload or {},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/attachments/{attachment_id}/order", summary="Upsert purchase order metadata for staged attachment")
def upsert_attachment_order(
    attachment_id: UUID,
    payload: dict,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    try:
        return upsert_order_for_stage_attachment(
            db,
            attachment_id=attachment_id,
            payload=payload or {},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/attachments/{attachment_id}/contract", summary="Upsert contract metadata for staged attachment")
def upsert_attachment_contract(
    attachment_id: UUID,
    payload: dict,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    try:
        return upsert_contract_for_stage_attachment(
            db,
            attachment_id=attachment_id,
            payload=payload or {},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/queue/stats", response_model=EmailStageQueueStatsResponse, summary="Mail-to-classify queue stats")
def queue_stats(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageQueueStatsResponse:
    mailbox = _default_mailbox()
    return EmailStageQueueStatsResponse(**build_queue_stats(db, mailbox=mailbox))


@router.get("/queue/reconciliation", summary="Queue vs committed mail reconciliation")
def queue_reconciliation(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    mailbox = _default_mailbox()
    return build_queue_graph_reconciliation(db, mailbox=mailbox)


@router.post("/queue/reset-errors", summary="Reset error queue rows to pending")
def queue_reset_errors(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    mailbox = _default_mailbox()
    rows = db.execute(
        select(MailToClassify).where(
            MailToClassify.mailbox == mailbox,
            MailToClassify.status == "error",
        )
    ).scalars().all()
    count = 0
    for row in rows:
        row.status = "pending"
        row.last_error = None
        count += 1
    db.commit()
    return {"reset": count}


@router.post("/queue/purge-blocked-folders", summary="Remove Postausgang/Sent from stage + classify queue")
def queue_purge_blocked_folders(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
    apply: bool = Query(default=True, description="False = dry-run counts only"),
) -> dict:
    mailbox = _default_mailbox()
    return purge_blocked_folder_stage_and_queue(db, mailbox=mailbox, apply=apply)


@router.post("/orders/sharepoint-sync", summary="Run one batch SharePoint copy for orders")
def orders_sharepoint_sync(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    from app.services.email_stage import process_pending_sharepoint_order_copies

    copied = process_pending_sharepoint_order_copies(db, limit=10)
    return {"copied": copied}


@router.get("/reconciliation", response_model=EmailStageReconciliationResponse, summary="Compare Graph vs Stage counts")
def reconciliation(
    top: int = 200,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EmailStageReconciliationResponse:
    mailbox = _default_mailbox()
    return EmailStageReconciliationResponse(**build_reconciliation(db, mailbox=mailbox, top=top))


@router.get("/timesheet-domain-concept", summary="Timesheet domain concept proposal")
def timesheet_domain_concept(
    _: User = Depends(get_current_user),
) -> dict:
    return get_timesheet_domain_concept()
