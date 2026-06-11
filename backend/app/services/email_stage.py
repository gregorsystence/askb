"""Stage-1 mailbox ingestion, classification and prematching."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import threading
import time
import unicodedata
import base64
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import requests
from sqlalchemy import and_, bindparam, delete, exists, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models.contractor import Contractor
from app.models.contractor_contact import ContractorContact
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.models.document import Document, DocumentType
from app.models.document_category import DocumentCategory
from app.models.document_project import DocumentProject
from app.models.document_other import DocumentOther
from app.models.document_invoice import DocumentInvoice
from app.models.document_invoice_wrong import DocumentInvoiceWrong
from app.models.document_bank_statement import DocumentBankStatement
from app.models.document_order import DocumentOrder
from app.models.document_contract import DocumentContract
from app.models.document_timesheet import DocumentTimesheet
from app.models.document_timesheet_line import DocumentTimesheetLine
from app.models.documents_email import (
    DocumentsEmail,
    DocumentsEmailAttachment,
    DocumentsEmailFolder,
    DocumentsEmailMatch,
    DocumentsEmailRecipient,
    DocumentsEmailThread,
)
from app.models.mail_stage import (
    MailStageActionEvent,
    MailStageAttachment,
    MailStageItem,
    MailStageMailboxState,
    MailStageRun,
)
from app.models.mail_to_classify import MailToClassify
from app.models.mail_storage import MailStorage, MailStorageAttachment
from app.models.mandant import Mandant
from app.models.mandant_contact import MandantContact
from app.models.subcontractor_invoice_entry import SubcontractorInvoiceEntry
from app.models.supplier import Supplier
from app.models.supplier_contact import SupplierContact
from app.models._base import DocumentSource, DocumentStatus, OwnerKind, ReviewStatus
from app.services.iasp_exclude import (
    IASP_SAFE_DOC_TOKENS as _IASP_SAFE_DOC_TOKENS_MODULE,
    add_iasp_exclusion as _iasp_add_exclusion,
    detect_iasp_mandant_invoice as _detect_iasp_mandant_invoice,
    detect_iasp_related as _detect_iasp_related,
    excluded_message_ids as _iasp_excluded_message_ids,
    is_iasp_excluded as _is_iasp_excluded,
)
from app.services.document_storage_path_registry import (
    get_sharepoint_url,
    ort_for_category_bucket,
    resolve_storage_directory,
)
from app.services.graph_mail import GraphMailClient, GraphMessage
from app.services.mail_body import apply_graph_message_body_to_stage_item, stage_item_mail_body_text, _strip_surrogates as _sanitize_text
from app.services.sharepoint import SharePointClient, SharePointError
from app.services.contractor_sharepoint_folders import (
    ensure_contractor_sharepoint_folder,
    sharepoint_folder_name_for_contractor,
    upload_scheine_document_to_sharepoint,
)
from app.services.bank_file_storage import build_bank_statement_filename, mandant_folder_name
from app.services.order_file_storage import (
    build_order_filename,
    customer_folder_name_no_spaces,
    order_bucket_for_entity_kind,
    resolve_customer_name,
    resolve_subcontractor_name,
)
from app.services.contract_file_storage import (
    build_contract_filename,
    resolve_contract_contractor_name,
    resolve_contract_customer_name,
)
from app.services.text_extraction import (
    detect_document_type_with_llm,
    extract_text_from_pdf_bytes,
    translate_to_german,
)
from app.services.ocr_fallback import (
    pdf_textlayer_looks_garbled,
    resolve_attachment_ocr_engine,
    run_scan_ocr_fallback,
    should_run_vision,
    text_is_usable,
)
from app.services.ocr_failure_utils import (
    build_ocr_alert,
    build_ocr_failure_breakdown,
    classify_ocr_failure_bucket,
    probe_openai_live_status,
    sanitize_text_for_db,
)
from app.services import document_invoices
from app.services import document_typed_storage
from app.services.document_office_convert import is_office_document
from app.services.zip_handling import expand_attachment_candidates
from app.services.convert_and_save_image import convert_and_save_image
from app.services.convert_and_save_doc import convert_and_save_doc, preview_pdf_path_for_source
from app.services.image_document_convert import is_raster_image_document
from app.services.document_import import REQUIRED_CODES as SHAREPOINT_REQUIRED_DOC_CODES
from app.services.invoice_policy_engine import (
    evaluate_policy,
    load_learning_proposal,
)
from app.schemas.invoice_policy import InvoiceInputContext, InvoiceProposalSet
from app.services.matchers.email_bool import (
    apply_identity_first_resolution as _apply_identity_first_resolution,
    apply_post_classification_matching as _apply_post_classification_matching,
    arbitrate_attachment_classification as _arbitrate_attachment_classification,
    build_email_first_stage_cache as _build_email_first_stage_cache,
    build_matching_token_blob as _build_matching_token_blob,
    choose_identity_candidate as _choose_identity_candidate,
    classify_mail_heuristic,
    effective_doc_type_code as _effective_doc_type_code,
    entity_from_classification as _entity_from_classification,
    extract_recipient_hints as _extract_recipient_hints,
    infer_mail_direction as _infer_mail_direction,
    invoice_priority_hint as _invoice_priority_hint,
    merge_recipient_address_hints as _merge_recipient_address_hints,
    normalize_token as _normalize,
    quality_from_score as _quality_from_score,
    recompute_item_matching as _recompute_item_matching,
    resolve_identity_candidates as _resolve_identity_candidates,
    resolve_matching_context as _resolve_matching_context,
    ensure_item_matching_context as _ensure_item_matching_context,
    resolve_message_classification as _resolve_message_classification,
    resolve_message_classification_with_shadow as _resolve_message_classification_with_shadow,
    resolve_staged_item_identity_for_commit as _resolve_staged_item_identity_for_commit,
    retry_identity_after_classification as _retry_identity_after_classification,
    apply_entity_email_doc_type_lock as _apply_entity_email_doc_type_lock,
    same_classification_family as _same_classification_family,
    collect_entity_domains as _collect_entity_domains,
)
from app.services.matchers.invoice_bool import (
    extract_invoice_date_with_evidence,
    extract_invoice_number_hint as _extract_invoice_number_hint,
    extract_tax_id_with_evidence,
    normalize_invoice_number_candidate as _normalize_invoice_number_candidate,
)
from app.services.matchers.route import evaluate_for_doctype
from app.services.matchers.classify_attachment import classify_attachment_after_text
from app.services.matchers.commit_route import CommitTarget, commit_for_doctype
from app.services.matchers.types import InputContext
from app.services.invoice_amount_extract import reconcile_invoice_amount_fields
from app.services.matchers.invoice_bool import (
    extract_best_invoice_amount as _extract_best_invoice_amount_impl,
    extract_invoice_amount_breakdown as _extract_invoice_amount_breakdown_impl,
    extract_total_for_currency as _extract_total_for_currency_impl,
    normalize_invoice_amounts,
)
from app.services.matchers.invoice_party_extract import (
    extract_invoice_party_fields as _extract_invoice_party_fields,
    extract_polish_dual_block_parties as _extract_polish_dual_block_parties,
)
from app.services.money_parse import normalize_money_string as _normalize_value_euro, parse_money_decimal as _parse_euro_decimal

settings = get_settings()
logger = logging.getLogger(__name__)
_MAIL_STAGE_SCHEMA_LOCK = threading.Lock()
_MAIL_STAGE_ATTACHMENTS_SCHEMA_READY = False


def _normalize_iasp_blob(text: str) -> str:
    """Lowercase + collapse whitespace runs to single space for IASP token matching."""
    return re.sub(r"\s+", " ", text.lower()).strip()


# ---------------------------------------------------------------------------
# Language detection helper
# ---------------------------------------------------------------------------

_DE_SIGNAL_WORDS = frozenset({
    "arbeitszeit", "monteur", "baustelle", "auftragsnummer",
    "kalenderwoche", "stundenzettel", "rechnung", "lieferant",
    "bestellung", "mitarbeiter", "datum",
})


def _text_is_already_german(text: str) -> bool:
    """Return True when ``text`` already contains enough German structural markers.

    Used before calling ``translate_to_german`` so that German OCR output
    (e.g. Kinetics timesheets) is not sent to the translation API — which
    would scramble whitespace-aligned column data.
    """
    low = text.lower()
    return sum(1 for s in _DE_SIGNAL_WORDS if s in low) >= 3

ENTITY_KINDS = {"subunternehmer", "subunternehmerkontakt", "kunde", "kundenkontakt", "mandant", "lieferant", "lieferantenkontakt", "finanzamt", "unknown"}
CUSTOMER_ENTITY_KINDS = frozenset({"kunde", "kundenkontakt", "mandant"})
_MANDANT_UNIVERSE_CACHE: dict[int, tuple[list[Any], list[Any]]] = {}
MATCHING_STATUSES = {"matched", "unmatched", "needs_review", "not_relevant"}
RUN_STATUSES = {"queued", "running", "paused", "done", "failed", "cancelled"}
RUN_STALE_AFTER_SECONDS_DEFAULT = 90
ACTION_TYPES = {
    "link_entity",
    "create_subunternehmer",
    "create_kunde",
    "create_mandant",
    "create_lieferant",
    "create_kundenkontakt",
    "create_subunternehmerkontakt",
    "create_lieferantenkontakt",
    "create_eingangsrechnung",
    "mark_mahnung",
    "mark_schein_processed",
    "upsert_document_metadata",
}

READY_CLASSIFICATIONS = {
    "subcontractor_timesheet",
    "customer_timesheet",
    "subcontractor_invoice",
    "supplier_invoice",
    "invoice_attachment",
    "purchase_order",
    "bank_statement",
    "contract",
    "a1",
    "first_aid_certificate",
    "trade_registration",
    "forklift_license",
    "welder_pass",
    "lift_platform_license",
    "insurance",
    "tax_certificate",
    "other_proof",
    "su_scheine",
}

SU_SCHEINE_DOC_CODES = {
    "a1",
    "first_aid_certificate",
    "trade_registration",
    "forklift_license",
    "welder_pass",
    "lift_platform_license",
    "insurance",
    "tax_certificate",
    "other_proof",
}


def _attachment_classification_code(att: MailStageAttachment, item: MailStageItem) -> str:
    features = dict(att.extracted_features or {})
    candidates = dict(features.get("classification_candidates") or {})
    manual = str(candidates.get("manual_override") or "").strip()
    if manual:
        return manual
    extracted = str(att.extracted_classification or "").strip()
    if extracted:
        return extracted
    hint = str(features.get("classification_hint") or "").strip()
    if hint:
        return hint
    return str(item.classification_type or "").strip()


def _refresh_attachment_classification_from_signals(
    item: MailStageItem,
    att: MailStageAttachment,
    *,
    mail_direction: str | None = None,
) -> None:
    """Re-apply signal arbitration for stored misclassifications (e.g. RG PDF -> tax_certificate).

    Priority 0 (highest): entity-kind remap for invoice family.
    When a confirmed entity_kind conflicts with the stored invoice sub-type,
    apply the same remap that apply_allowed_entity_kind_gate would do.
    This is the single authoritative post-match correction path.
    Skipped when a manual_attachment_classification user-override is present.
    """
    from app.services.matchers.classification_arbitrator import arbitrate_doc_type_signals

    stored = _attachment_classification_code(att, item)
    if not stored:
        return
    features = dict(att.extracted_features or {})
    # --- Priority 0: entity-kind remap for invoice family -----------------
    # Runs after entity matching when entity_kind is confirmed (not unknown/None).
    # Only applies when there is NO manual user override on the attachment.
    _candidates = dict(features.get("classification_candidates") or {})
    _has_manual = bool(str(_candidates.get("manual_override") or "").strip())
    if not _has_manual:
        _ek = str(item.entity_kind or "").strip().lower()
        _stored_eff = _effective_doc_type_code(stored)
        _remap: str | None = None
        if _stored_eff == "supplier_invoice" and _ek == "subunternehmer":
            _remap = "subcontractor_invoice"
        elif _stored_eff == "subcontractor_invoice" and _ek in {"lieferant", "lieferantenkontakt"}:
            _remap = "supplier_invoice"
        if _remap:
            att.extracted_classification = _remap
            features["classification_hint"] = _remap
            _flags = list(features.get("analysis_flags") or [])
            _flags.append(f"entity_kind_remap:{_stored_eff}->{_remap}")
            features["analysis_flags"] = _flags[-20:]
            att.extracted_features = features
            return
    # --- End Priority 0 ---------------------------------------------------
    text = str(features.get("translation_text_de") or att.ocr_text or "")
    stored_eff = _effective_doc_type_code(stored)
    from app.services.matchers.classification_validate import _has_strong_schein_doc_marker

    reasons_payload = dict(item.matching_reasons or {})
    att_text_for_marker = str(features.get("translation_text_de") or features.get("invoices_text_original") or att.ocr_text or "")
    if str(reasons_payload.get("mail_classification") or "").strip() == "email_rechnungen":
        if stored_eff in SU_SCHEINE_DOC_CODES | {"tax_certificate", "other_proof", "su_scheine"}:
            # A document with strong schein markers must not be overridden by the mail subject bucket.
            if _has_strong_schein_doc_marker(att_text_for_marker, stored_eff):
                return
            forced = (
                "subcontractor_invoice"
                if str(item.entity_kind or "").strip() == "subunternehmer"
                else (
                    "supplier_invoice"
                    if str(item.entity_kind or "").strip() == "lieferant"
                    else "subcontractor_invoice"
                )
            )
            att.extracted_classification = forced
            features["classification_hint"] = forced
            features["classification_arbitration_override"] = ["mail_invoice_hierarchy_lock"]
            att.extracted_features = features
            return
    signal_code, reasons = arbitrate_doc_type_signals(
        subject=item.subject,
        sender=item.sender_email,
        attachment_names=[att.attachment_name],
        document_text=text,
        heuristic_code=stored,
        mail_direction=mail_direction,
        entity_kind=item.entity_kind,
    )
    if not signal_code:
        return
    signal_eff = _effective_doc_type_code(signal_code)
    if signal_eff == stored_eff:
        return
    if stored_eff in {"tax_certificate", "a1"} and signal_eff in {"subcontractor_invoice", "supplier_invoice"}:
        # Only override when there is no strong schein marker in the document text.
        if _has_strong_schein_doc_marker(att_text_for_marker, stored_eff):
            return
        att.extracted_classification = signal_code
        features["classification_hint"] = signal_code
        features["classification_arbitration_override"] = reasons
        att.extracted_features = features
        return
    if str(reasons_payload.get("mail_classification") or "").strip() == "email_rechnungen":
        if stored_eff in SU_SCHEINE_DOC_CODES | {"tax_certificate", "other_proof", "su_scheine"}:
            # Same guard: strong schein document wins over mail-bucket invoice lock.
            if _has_strong_schein_doc_marker(att_text_for_marker, stored_eff):
                return
            forced = (
                "subcontractor_invoice"
                if str(item.entity_kind or "").strip() == "subunternehmer"
                else (
                    "supplier_invoice"
                    if str(item.entity_kind or "").strip() == "lieferant"
                    else (signal_code if signal_eff in {"subcontractor_invoice", "supplier_invoice"} else "subcontractor_invoice")
                )
            )
            att.extracted_classification = forced
            features["classification_hint"] = forced
            features["classification_arbitration_override"] = ["mail_invoice_hierarchy_lock"] + list(reasons or [])
            att.extracted_features = features


def _attachment_is_scheine_type(att: MailStageAttachment, item: MailStageItem) -> bool:
    code = _effective_doc_type_code(_attachment_classification_code(att, item))
    return code in SU_SCHEINE_DOC_CODES or code in {"other_proof", "su_scheine"}


def _maybe_demote_mail_invoice_when_attachments_non_invoice(
    item: MailStageItem,
    raw_codes: list[str],
) -> None:
    """Attachment-first: mail subject invoice lock must not override non-invoice attachments."""
    if not raw_codes:
        return
    mail_code = _effective_doc_type_code(item.classification_type or "")
    if mail_code not in INVOICE_CLASSIFICATIONS:
        return
    att_effective = {_effective_doc_type_code(code) for code in raw_codes}
    if att_effective & set(INVOICE_CLASSIFICATIONS):
        return
    reasons = dict(item.matching_reasons or {})
    if reasons.get("mail_classification_manual") or reasons.get("manual_classification_override"):
        return
    if len(set(raw_codes)) == 1:
        item.classification_type = raw_codes[0]
    elif all(
        _effective_doc_type_code(code) in SU_SCHEINE_DOC_CODES | {"other_proof", "su_scheine"}
        for code in raw_codes
    ):
        item.classification_type = "su_scheine"
    reasons.pop("mail_level_invoice_lock", None)
    reasons["mail_type_attachment_override"] = "attachment_first_non_invoice"
    item.matching_reasons = reasons


def _recompute_item_classification_aggregate(db: Session, item: MailStageItem) -> None:
    attachments = list_stage_attachments(db, item_id=item.id)
    if not attachments:
        return
    raw_codes: list[str] = []
    for att in attachments:
        code = str(_attachment_classification_code(att, item) or "").strip()
        if code:
            raw_codes.append(code)
    if not raw_codes:
        return
    unique_raw = set(raw_codes)
    if len(unique_raw) == 1:
        item.classification_type = raw_codes[0]
        _maybe_apply_mail_email_type_invoice_override(item, raw_codes)
        return
    scheine_only = all(
        _effective_doc_type_code(code) in SU_SCHEINE_DOC_CODES | {"other_proof", "su_scheine"}
        for code in raw_codes
    )
    if scheine_only:
        item.classification_type = "su_scheine"
        return
    effective_set = {_effective_doc_type_code(code) for code in raw_codes}
    if len(effective_set) == 1:
        item.classification_type = raw_codes[0]
    _maybe_apply_mail_email_type_invoice_override(item, raw_codes)
    _maybe_demote_mail_invoice_when_attachments_non_invoice(item, raw_codes)


def _maybe_apply_mail_email_type_invoice_override(item: MailStageItem, attachment_codes: list[str]) -> None:
    """When mail was classified as email* but attachment is invoice, promote mail type to invoice."""
    mail_code = str(item.classification_type or "").strip()
    if mail_code not in {"emailcustomers", "emailcontractors", "emailsuppliers"}:
        return
    reasons = dict(item.matching_reasons or {})
    if reasons.get("mail_classification_manual") or reasons.get("manual_classification_override"):
        return
    invoice_codes = [
        code
        for code in attachment_codes
        if _effective_doc_type_code(code) in {"subcontractor_invoice", "supplier_invoice"}
    ]
    if invoice_codes:
        item.classification_type = invoice_codes[0]
        reasons["mail_type_attachment_override"] = True
        item.matching_reasons = reasons


def _collect_attachment_document_text(db: Session, item: MailStageItem) -> str | None:
    attachments = list_stage_attachments(db, item_id=item.id)
    return _build_message_text(item, attachments)


def _apply_ingest_mail_classification(
    db: Session,
    *,
    run,
    msg,
    item: MailStageItem,
    attachment_names: list[str],
    recipient_hints: list[str],
    mail_direction: str,
    email_first_cache: dict[str, Any],
    identity_result: dict[str, Any],
    folder_path: str | None,
    folder_name: str | None,
    graph_recipients: list[Any],
    non_inline_attachment_meta: list[Any],
    document_text: str | None = None,
) -> tuple[str, str, dict[str, Any]]:
    """Run mail-level buzzword classification after P1 identity (and optional textread)."""
    from app.services.contact_coverage import build_contact_coverage
    from app.services.matchers.email_bool import coerce_mail_storage_classification

    reasons_payload = dict(item.matching_reasons or {})
    identity_match_basis = reasons_payload.get("identity_match_basis")
    if document_text is None and bool(item.has_attachments):
        document_text = _collect_attachment_document_text(db, item)
    attachment_texts = [
        str(a.ocr_text).strip()
        for a in list_stage_attachments(db, item_id=item.id)
        if a.ocr_text and str(a.ocr_text).strip()
    ]

    _live_mail_check_update(
        run_id=run.id,
        mailbox=run.mailbox,
        message_id=msg.id,
        check_name="doc_classification",
        status="running",
        percent=50,
        detail="classifying_message",
    )
    classification, cls_source = _resolve_message_classification_with_shadow(
        db,
        subject=msg.subject,
        sender_email=msg.sender_email,
        sender_name=msg.sender_name,
        body_preview=stage_item_mail_body_text(item),
        attachment_names=attachment_names,
        locked_entity_kind=identity_result.get("identity_kind"),
        document_text=document_text,
        identity_match_basis=identity_match_basis if isinstance(identity_match_basis, dict) else None,
        mail_direction=mail_direction,
    )
    mail_class, mail_cls_source = coerce_mail_storage_classification(db, classification, source=cls_source)
    item.classification_type = classification
    _live_mail_check_update(
        run_id=run.id,
        mailbox=run.mailbox,
        message_id=msg.id,
        check_name="mail_classification",
        status="done",
        percent=100,
        detail=f"classification:{classification} ({cls_source})",
    )
    if _retry_identity_after_classification(
        db,
        item,
        classification=classification,
        attachment_names=attachment_names,
        attachment_texts=attachment_texts,
    ):
        identity_result = {
            "state": "resolved",
            "identity_kind": item.entity_kind,
            "confidence": float(item.prematch_confidence or 0.0),
            "reason": str(item.prematch_reason or "identity_post_classification_resolve"),
        }
    if (
        (
            _effective_doc_type_code(classification) in INVOICE_CLASSIFICATIONS
            or str(mail_class or "").strip() == "email_rechnungen"
        )
        and bool(non_inline_attachment_meta)
    ):
        reasons_payload_pre = dict(item.matching_reasons or {})
        reasons_payload_pre["mail_level_invoice_lock"] = True
        item.matching_reasons = reasons_payload_pre
    _apply_post_classification_matching(
        db,
        item=item,
        classification=classification,
        identity_result=identity_result,
        subject=msg.subject,
        attachment_names=attachment_names,
    )
    if identity_result.get("identity_kind") in {"subunternehmer", "lieferant"} and classification in {
        "subcontractor_invoice",
        "supplier_invoice",
    }:
        classification = (
            "subcontractor_invoice"
            if identity_result.get("identity_kind") == "subunternehmer"
            else "supplier_invoice"
        )
        item.classification_type = classification
        cls_source = f"{cls_source}+identity_lock"
    _apply_entity_email_doc_type_lock(item, has_attachments=bool(non_inline_attachment_meta))
    reasons_payload = dict(item.matching_reasons or {})
    reasons_payload["classification_source"] = cls_source
    entity_locked_mail = str(reasons_payload.get("mail_classification") or "").strip()
    if entity_locked_mail:
        reasons_payload["mail_classification_source"] = (
            reasons_payload.get("mail_classification_source") or "entity_kind_lock"
        )
    else:
        reasons_payload["mail_classification"] = mail_class
        reasons_payload["mail_classification_source"] = mail_cls_source
    reasons_payload["email_first_cache"] = email_first_cache
    reasons_payload["recipient_addresses"] = recipient_hints
    reasons_payload["mail_direction"] = mail_direction
    reasons_payload["counterparty_emails"] = _resolve_matching_context(
        sender_email=msg.sender_email,
        body_preview=stage_item_mail_body_text(item),
        mailbox=run.mailbox,
        source_folder_path=folder_path,
        source_folder_name=folder_name,
        graph_recipients=graph_recipients,
        matching_reasons={
            "recipient_addresses": recipient_hints,
            "mail_direction": mail_direction,
        },
    ).get("counterparty_emails") or []
    reasons_payload["contact_coverage"] = build_contact_coverage(
        db,
        sender_email=item.sender_email,
        entity_kind=item.entity_kind,
        entity_id=item.prematch_entity_id,
    )
    item.matching_reasons = reasons_payload
    _live_mail_check_update(
        run_id=run.id,
        mailbox=run.mailbox,
        message_id=msg.id,
        check_name="doc_classification",
        status="done",
        percent=100,
        detail=f"classification:{classification} ({cls_source})",
    )
    _live_mail_check_update(
        run_id=run.id,
        mailbox=run.mailbox,
        message_id=msg.id,
        check_name="doc_entity_match",
        status="done",
        percent=100,
        detail=item.prematch_reason or item.matching_status,
    )
    return classification, cls_source, identity_result


def _finalize_item_classification_after_enrichment(db: Session, item: MailStageItem) -> None:
    """Derive mail-level classification from attachment consensus after OCR enrichment."""
    if _has_manual_override(item) or not bool(item.has_attachments):
        return
    previous = str(item.classification_type or "").strip()
    _recompute_item_classification_aggregate(db, item)
    current = str(item.classification_type or "").strip()
    if not current or current == previous:
        return
    reasons_payload = dict(item.matching_reasons or {})
    prior_source = str(reasons_payload.get("classification_source") or "mail_heuristic")
    reasons_payload["classification_source"] = f"{prior_source}+attachment_consensus"
    reasons_payload["attachment_consensus_override"] = {"from": previous or None, "to": current}
    item.matching_reasons = reasons_payload


def _apply_attachment_classification(
    db: Session,
    *,
    att: MailStageAttachment,
    item: MailStageItem,
    classification_code: str,
    reason: str = "manual_attachment_classification",
) -> None:
    code = str(classification_code or "").strip()
    if not code:
        return
    att.extracted_classification = code
    features = dict(att.extracted_features or {})
    features["classification_hint"] = code
    candidates = dict(features.get("classification_candidates") or {})
    candidates["final"] = code
    candidates["manual_override"] = code
    candidates["reason"] = reason
    features["classification_candidates"] = candidates
    flags = list(features.get("analysis_flags") or [])
    if reason not in flags:
        flags.append(reason)
    features["analysis_flags"] = flags[-20:]
    features.pop("invoice_preview_cached", None)
    features.pop("document_preview_cached", None)
    att.extracted_features = features
    item_code = _effective_doc_type_code(code)
    if str(att.ocr_status or "") == "done":
        try:
            if item_code in INVOICE_ATTACHMENT_CLASSIFICATIONS:
                att_preview = build_attachment_invoice_attachment_preview(item, att, db=db)
                invoice_cached = {
                    "prefill": att_preview.get("prefill") or {},
                    "field_meta": att_preview.get("field_meta") or {},
                    "fillable_fields": att_preview.get("fillable_fields") or [],
                    "fillable_count": int(att_preview.get("fillable_count") or 0),
                    "fillable_total": int(att_preview.get("fillable_total") or 0),
                    "required_missing": list(att_preview.get("required_missing") or []),
                    "validation_flags": list(att_preview.get("validation_flags") or []),
                }
                document_preview = build_attachment_document_preview(item, att)
                document_cached = {
                    "prefill": document_preview.get("prefill") or {},
                    "fillable_fields": document_preview.get("fillable_fields") or [],
                    "fillable_count": int(document_preview.get("fillable_count") or 0),
                    "fillable_total": int(document_preview.get("fillable_total") or 0),
                    "required_missing": list(document_preview.get("required_missing") or []),
                    "validation_flags": list(document_preview.get("validation_flags") or []),
                }
                features = dict(att.extracted_features or {})
                features["invoice_preview_cached"] = invoice_cached
                features["document_preview_cached"] = document_cached
            elif item_code in INVOICE_CLASSIFICATIONS:
                invoice_cached, document_cached = _rebuild_invoice_preview_cache(item, att)
                features = dict(att.extracted_features or {})
                features["invoice_preview_cached"] = invoice_cached
                features["document_preview_cached"] = document_cached
            else:
                document_preview = build_attachment_document_preview(item, att)
                features = dict(att.extracted_features or {})
                features["document_preview_cached"] = {
                    "prefill": document_preview.get("prefill") or {},
                    "fillable_fields": document_preview.get("fillable_fields") or [],
                    "fillable_count": int(document_preview.get("fillable_count") or 0),
                    "fillable_total": int(document_preview.get("fillable_total") or 0),
                    "required_missing": list(document_preview.get("required_missing") or []),
                    "validation_flags": list(document_preview.get("validation_flags") or []),
                }
                features.pop("invoice_preview_cached", None)
            att.extracted_features = features
        except Exception:  # noqa: BLE001
            pass
    _recompute_item_classification_aggregate(db, item)


INVOICE_CLASSIFICATIONS = {
    "subcontractor_invoice",
    "supplier_invoice",
    "ausgangsrechnung",
}

INVOICE_ATTACHMENT_CLASSIFICATIONS = frozenset({"invoice_attachment"})

INVOICE_ATTACHMENT_PREFILL_FIELDS = [
    "invoice_nr",
    "bestellnummer",
    "projektnummer",
    "kostenart",
    "value_net_euro",
    "currency",
]

CLASSIFICATION_TO_DOC_TYPE = {
    "subcontractor_invoice": "subcontractor_invoice",
    "supplier_invoice": "supplier_invoice",
    "ausgangsrechnung": "ausgangsrechnung",
    "invoice_attachment": "invoice_attachment",
    "subcontractor_timesheet": "subcontractor_timesheet",
    "customer_timesheet": "customer_timesheet",
    "purchase_order": "purchase_order",
    "contract": "contract",
    "other_proof": "other_proof",
    "other": "other",
    "eingangsrechnung_subunternehmer": "subcontractor_invoice",
    "eingangsrechnung_lieferant": "supplier_invoice",
    "stundenzettel_subunternehmer": "subcontractor_timesheet",
    "stundenabrechnung_kunde": "customer_timesheet",
    # Legacy / short codes normalised to canonical timesheet types
    "stundenzettel": "stundenzettel",
    "timesheet": "subcontractor_timesheet",
    "stundennachweis": "subcontractor_timesheet",
    "stundenabrechnung": "subcontractor_timesheet",
    "internal_timesheet": "customer_timesheet",
    "bestellung_kunde": "purchase_order",
    "scheine_subunternehmer": "other_proof",
    "su_scheine": "su_scheine",
    "mahnungseingang": "mahnung",
    "sonstiges": "other",
    # Construction plans — canonical + common German/Polish variants
    "construction_plan": "construction_plan",
    "bauplan": "construction_plan",
    "baustellenplan": "construction_plan",
    "rzut": "construction_plan",
    "plan_budowy": "construction_plan",
    "technische_zeichnung": "construction_plan",
    "zeichnung": "construction_plan",
}

STORAGE_CONCEPT_GREEN = set(SHAREPOINT_REQUIRED_DOC_CODES + ["a1", "tax_certificate"])
STORAGE_CONCEPT_YELLOW = {
    "subcontractor_invoice",
    "supplier_invoice",
    "ausgangsrechnung",
    "invoice_attachment",
    "subcontractor_timesheet",
    "customer_timesheet",
    "purchase_order",
    "contract",
}

MATCHING_CHECK_KEYS = [
    "p1_exact_file_hash_match",
    "p2_ocr_doc_classification",
    "p3_sender_email_matches_subunternehmer",
    "p3_sender_email_matches_lieferant",
    "p3_token_match_supplier",
    "p3_token_match_subunternehmer",
    "p3_token_match_kunde",
    "p3_token_match_kundenkontakt",
]

LIVE_CHECK_TITLES = {
    "stage_lookup": "Stage-Abgleich",
    "attachment_fetch": "Anhang laden",
    "ocr": "OCR",
    "ocr_enrichment": "OCR-Enrichment",
    "mail_entity_match": "Mail-Entität",
    "mail_classification": "Mail-Klassifizierung",
    "doc_classification": "Dokument-Klassifizierung",
    "doc_entity_match": "Dokument-Entität",
    "master_data_prep": "Stammdaten-Vorbereitung",
    "persist": "Persistenz",
    # legacy alias consumed by older live rows
    "entity_match": "Entitäts-Matching",
}
LIVE_CHECK_ORDER = [
    "stage_lookup",
    "attachment_fetch",
    "ocr",
    "ocr_enrichment",
    "mail_entity_match",
    "mail_classification",
    "doc_classification",
    "doc_entity_match",
    "master_data_prep",
    "persist",
]
_RUN_LIVE_LOG: dict[str, dict[str, Any]] = {}
_RUN_LIVE_LOCK = threading.RLock()
_ATTACHMENT_ANALYSIS_LOCK = threading.Lock()

# ---------------------------------------------------------------------------
# Attachment skip filter — never ingest these as stage documents.
# Covers Outlook inline-image embeds (image001.png, image002.jpg …),
# email signatures, and other noise that is never a business document.
# Add new patterns here; each entry is a compiled regex matched against the
# lowercased filename.
#
# CONSERVATIVE: only well-known Outlook/email noise patterns.
# DO NOT add generic image patterns — JPEGs/PNGs may be real business
# documents (Kinetics timesheets, WhatsApp photos, handwritten Stundenzettel).
# ---------------------------------------------------------------------------
_SKIP_ATTACHMENT_NAME_PATTERNS: list[re.Pattern[str]] = [
    # Numbered inline Outlook embeds: image001.png, image002.jpg …
    re.compile(r"^image\d{1,4}\.(png|jpe?g|gif|bmp)$"),
    # Outlook inline CID embeds with random suffix: Outlook-<hex/alphanum>.png
    re.compile(r"^outlook-[a-z0-9]{4,}\.(png|jpe?g|gif|bmp)$", re.I),
    # Generic signature / logo / icon noise
    re.compile(r"^signature\d*\.(png|jpe?g|gif|bmp)$"),
    re.compile(r"^logo_?\d*x?\.(png|jpe?g|gif|bmp)$"),
    re.compile(r"^icon_?\d*x?\.(png|jpe?g|gif|bmp)$"),
    # Outlook TNEF / S-MIME artefacts
    re.compile(r"^winmail\.dat$"),
    re.compile(r"^smime\.p7s$"),
    re.compile(r"^application\.ms-tnef$"),
]


def _is_attachment_noise(name: str, mime: str, size: int) -> bool:  # noqa: ARG001
    """Return True if this attachment should never be ingested as a stage document.

    Only matches well-known Outlook/email noise patterns.  Generic images
    (JPEGs, PNGs with descriptive names) are intentionally kept because they
    may be real business documents (timesheets, photos of documents, etc.).
    """
    name_lower = (name or "").strip().lower()
    for pattern in _SKIP_ATTACHMENT_NAME_PATTERNS:
        if pattern.match(name_lower):
            return True
    return False


def _has_manual_override(item: MailStageItem) -> bool:
    from app.services.mail_stage_matching_contract import has_manual_entity_override

    return has_manual_entity_override(item)


def _has_blocking_manual_override(item: MailStageItem) -> bool:
    """Block auto identity re-match after explicit user edits."""
    if not _has_manual_override(item):
        return False
    kind = str(item.entity_kind or "").strip()
    return bool(kind and kind != "unknown")


def _clear_orphan_manual_override(item: MailStageItem) -> bool:
    """Drop manual_override when no entity was left selected (stale lock after clear/edit)."""
    from app.services.mail_stage_matching_contract import clear_manual_entity_override, read_entscheidung

    if _has_blocking_manual_override(item):
        return False
    reasons = read_entscheidung(item)
    if not reasons.get("manual_override"):
        return False
    clear_manual_entity_override(item)
    _reconcile_matching_blockers(item)
    return True


def _set_manual_override(item: MailStageItem) -> None:
    from app.services.mail_stage_matching_contract import set_manual_entity_override

    set_manual_entity_override(item)
    _reconcile_matching_blockers(item)


def _reconcile_matching_blockers(item: MailStageItem) -> None:
    """Clear stale identity flags once row fields satisfy a resolved match."""
    from app.services.mail_stage_matching_contract import read_legacy_flat, write_entscheidung

    reasons = read_legacy_flat(item)
    entity_kind = str(item.entity_kind or "").strip()
    entity_ok = entity_kind not in {"", "unknown"}
    prematch_ok = bool(str(item.prematch_entity_id or "").strip())
    contact_id = str(
        reasons.get("prematch_contact_id") or reasons.get("mandant_contact_id") or ""
    ).strip()
    contact_ok = bool(contact_id)
    matching_status = str(item.matching_status or "").strip()
    identity_source = str(reasons.get("identity_source") or "").strip().lower()
    patch: dict[str, Any] = {}
    if entity_ok and prematch_ok:
        patch["identity_conflict"] = False
    if contact_ok:
        patch["contact_create_suggested"] = False
    if entity_ok and prematch_ok and (
        contact_ok
        or matching_status == "matched"
        or identity_source == "exact_email"
        or reasons.get("manual_override")
    ):
        patch["commit_eligible"] = True
    mail_class = str(
        reasons.get("mail_classification") or getattr(item, "classification_type", "") or ""
    ).strip()
    if entity_ok and prematch_ok and contact_ok and mail_class:
        item.matching_score = 1.0
        item.matching_quality = "green"
        if matching_status not in {"not_relevant"}:
            item.matching_status = "matched"
    if patch:
        write_entscheidung(item, patch)


def _reconcile_matching_blockers_with_contact(db: Session, item: MailStageItem) -> None:
    _reconcile_matching_blockers(item)
    from app.services.matchers.email_bool import ensure_entity_derived_contact

    ensure_entity_derived_contact(db, item)


def _parse_dt(value: str | None) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return None


def _derive_thread_key(*, conversation_id: str | None, internet_message_id: str | None, message_id: str) -> str:
    if conversation_id and str(conversation_id).strip():
        return str(conversation_id).strip()
    if internet_message_id and str(internet_message_id).strip():
        return str(internet_message_id).strip()
    return str(message_id).strip()


def _is_invoice_classification(classification_type: str | None) -> bool:
    return _effective_doc_type_code(classification_type) in INVOICE_CLASSIFICATIONS


def _storage_concept_status(doc_type_code: str | None) -> tuple[str, str]:
    code = (doc_type_code or "").strip()
    if not code:
        return "red", "kein Speicherkonzept"
    if code in STORAGE_CONCEPT_GREEN:
        return "green", "Speicherkonzept vorhanden"
    if code in STORAGE_CONCEPT_YELLOW:
        return "yellow", "Speicherkonzept im Aufbau"
    return "red", "kein Speicherkonzept"


def _classification_aliases(doc_type_code: str) -> set[str]:
    aliases = {doc_type_code}
    for legacy_key, mapped in CLASSIFICATION_TO_DOC_TYPE.items():
        if mapped == doc_type_code:
            aliases.add(legacy_key)
    return aliases


def _split_person_name(value: str | None, *, sender_email: str | None = None) -> tuple[str | None, str | None]:
    from app.services.matchers.bool_createcontact import resolve_contact_name_fields

    first_name, last_name = resolve_contact_name_fields(
        sender_email=sender_email,
        sender_name=value,
    )
    return last_name, first_name


def _proper_case_words(value: str | None) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    parts = re.split(r"(\s+|[-/])", text)
    out: list[str] = []
    for part in parts:
        if not part:
            continue
        if re.fullmatch(r"\s+|[-/]", part):
            out.append(part)
            continue
        if part.isupper() or part.islower():
            out.append(part[:1].upper() + part[1:].lower() if len(part) > 1 else part.upper())
        else:
            out.append(part[:1].upper() + part[1:])
    return "".join(out)


def _sanitize_company_candidate(value: str | None) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    text = text.replace("**", " ")
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" -:;,.")
    if not text:
        return None
    low = text.lower()
    if any(
        token in low
        for token in (
            "rechnungsnummer",
            "invoice no",
            "kwota",
            "warto",
            "summe",
            "razem",
            "seite ",
            "ist verpflichtet",
            "mehrwertsteuer",
            "finanzamt",
            "gesetzliche",
            "abzuführen",
            "odprowadzenia",
            "zahlungsart",
            "zahlungsbedingungen",
            "zahlungskonditionen",
            "zahlbar",
            "überweisung",
            "ueberweisung",
            "iban",
            "swift",
            "bic",
            "gemäß",
            "gemaess",
            "ustg",
            "13b",
            "reverse charge",
            "steuerschuldnerschaft",
        )
    ):
        return None
    if re.search(r"(€|eur|pln|zł|zl)\b", low):
        return None
    from app.services.matchers.invoice_bool import looks_like_recipient_label_garbage

    if looks_like_recipient_label_garbage(text):
        return None
    digit_count = sum(ch.isdigit() for ch in text)
    if digit_count > 0 and (digit_count / max(1, len(text))) > 0.25:
        return None
    return text[:255]


def _has_reverse_charge_hint(text: str | None) -> bool:
    low = str(text or "").lower()
    return bool(
        re.search(
            r"(§?\s*13\s*b|13b\s*ustg|reverse\s*charge|steuerschuldnerschaft|empfaenger\s+schuldet|recipient\s+liable)",
            low,
            flags=re.I,
        )
    )


def _normalize_invoice_prefill_strings(prefill: dict[str, Any]) -> dict[str, Any]:
    title_case_fields = {
        "sender_name",
        "sender_firstname",
        "sender_company",
        "sender_street",
        "sender_city",
        "sender_country",
        "recipient_name",
        "recipient_firstname",
        "recipient_company",
        "recipient_street",
        "recipient_city",
        "recipient_country",
    }
    out = dict(prefill or {})
    for key in title_case_fields:
        out[key] = _proper_case_words(out.get(key))
    out["sender_company"] = _sanitize_company_candidate(out.get("sender_company"))
    out["recipient_company"] = _sanitize_company_candidate(out.get("recipient_company"))
    if _sanitize_company_candidate(out.get("recipient_name")) is None and _has_reverse_charge_hint(out.get("recipient_name")):
        out["recipient_name"] = None
    if out.get("sender_email"):
        out["sender_email"] = str(out["sender_email"]).strip().lower()
    return out


def _extract_contact_fields_from_text(text: str | None, fallback_email: str | None = None) -> dict[str, Any]:
    blob = (text or "").strip()
    if not blob:
        return {"sender_email": fallback_email}
    email_match = re.search(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", blob, flags=re.I)
    plz_city_match = re.search(r"\b(\d{4,5})\s+([A-Za-zÄÖÜäöüß\-\s]{2,})", blob)
    street_match = re.search(r"([A-Za-zÄÖÜäöüß\-\s]{3,})\s+(\d+[a-zA-Z]?)", blob)
    company_line = None
    company_line_pattern = re.compile(
        r"(sp\.?\s*z\.?\s*o\.?\s*o\.?|gmbh|ug|ag|kg|ohg|e\.k\.|s\.?a\.?|s\.?r\.?l\.?|services?|technik|fotografie|budownictwo|firma)",
        flags=re.I,
    )
    for line in [ln.strip() for ln in re.split(r"[\r\n]+", blob) if ln.strip()]:
        if len(line) > 140:
            continue
        if re.search(r"(€|eur|pln|zł|zl)\b", line, flags=re.I):
            continue
        if re.search(r"(rechnungsnummer|invoice|faktura|kwota|wartość|wartosc|summe|razem)", line, flags=re.I):
            continue
        if company_line_pattern.search(line):
            company_line = line
            break
    return {
        "sender_email": (email_match.group(0).strip() if email_match else fallback_email),
        "sender_street": (street_match.group(1).strip() if street_match else None),
        "sender_hausnr": (street_match.group(2).strip() if street_match else None),
        "sender_plz": (plz_city_match.group(1).strip() if plz_city_match else None),
        "sender_city": (plz_city_match.group(2).strip() if plz_city_match else None),
        "sender_company": _sanitize_company_candidate(company_line),
    }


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
    "value_vat_percent",
    "value_gross_euro",
    "tax_exchange",
]


def _invoice_fillable_counts_from_features(features: dict[str, Any] | None) -> tuple[int, int]:
    """Single SoT: derive fillable counts from invoice_preview_cached (prefill fallback)."""
    cached = dict(features or {})
    invoice_cached = dict(cached.get("invoice_preview_cached") or cached)
    total = int(invoice_cached.get("fillable_total") or len(INVOICE_PREFILL_FIELDS))
    count = int(invoice_cached.get("fillable_count") or 0)
    if count > 0:
        return count, total
    prefill = dict(invoice_cached.get("prefill") or invoice_cached.get("invoice_prefill") or {})
    if not prefill:
        return 0, total
    count = sum(1 for key in INVOICE_PREFILL_FIELDS if _has_prefill_value(prefill.get(key)))
    return count, total


def _document_fill_percent_from_attachments(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[Any],
) -> int:
    """Document matching bar: same SoT as build_document_matching_summary (not invoice fill ratio)."""
    if not attachments:
        return 100
    from app.services.matchers.email_bool import build_document_matching_summary

    return int(build_document_matching_summary(db, item=item, attachments=attachments).get("percent") or 0)


def _extract_row_invoice_duplicate_preview(
    item: MailStageItem,
    attachments: list[Any],
) -> dict[str, Any] | None:
    """Summarize invoice duplicate preview for Stage-1 table (first invoice attachment with existing member)."""
    for att in attachments:
        att_code = _effective_doc_type_code(_attachment_classification_code(att, item))
        if att_code not in INVOICE_CLASSIFICATIONS:
            continue
        features = dict(getattr(att, "extracted_features", None) or {})
        cached = dict(features.get("invoice_preview_cached") or {})
        dup = dict(cached.get("invoice_duplicate_preview") or {})
        if not dup:
            continue
        existing = list(dup.get("existing_members") or [])
        if not existing:
            continue
        first = existing[0] if isinstance(existing[0], dict) else {}
        existing_id = str(first.get("row_id") or first.get("attachment_id") or "").strip() or None
        role = str(dup.get("resolution_role") or "").strip().lower() or None
        return {
            "has_duplicate": True,
            "resolution_role": role,
            "existing_invoice_id": existing_id,
            "existing_storage": str(first.get("storage") or "documents_invoices"),
            "duplicate_group_id": dup.get("duplicate_group_id"),
            "invoice_nr": first.get("invoice_nr"),
            "attachment_id": str(att.id),
        }
    return None


def _enrich_matching_reasons_for_display(
    db: Session,
    *,
    item: MailStageItem,
    mail_preview: dict[str, Any],
    attachments: list[Any],
) -> dict[str, Any]:
    """Compose API/live-log matching_reasons without persisting to the stage item."""
    from app.services.mail_stage_matching_contract import compose_matching_reasons_for_api

    return compose_matching_reasons_for_api(
        db,
        item=item,
        mail_preview=mail_preview,
        attachments=attachments,
    )

INVOICE_AUTO_EXTRACTION_FIELDS = {
    "invoice_nr",
    "invoice_date",
    "tax_id",
    "value_net_euro",
    "value_vat_euro",
    "value_vat_percent",
    "value_gross_euro",
    "tax_exchange",
}

DOCUMENT_PREFILL_FIELDS = [
    "document_number",
    "issuer_name",
    "issue_date",
    "valid_from",
    "valid_until",
    "notes",
]

TIMESHEET_PREFILL_FIELDS = [
    "period_start",
    "period_end",
    "total_hours",
    "worker_name",
    "notes",
]

ORDER_PREFILL_FIELDS = [
    "order_number",
    "project_number",
    "contract_number",
    "order_date",
    "service_period_start",
    "service_period_end",
    "value_net_euro",
    "value_vat_percent",
    "value_vat_euro",
    "value_gross_euro",
    "auftraggeber_company",
    "auftraggeber_street",
    "auftraggeber_hausnr",
    "auftraggeber_plz",
    "auftraggeber_city",
    "auftraggeber_country",
    "auftragnehmer_company",
    "auftragnehmer_street",
    "auftragnehmer_hausnr",
    "auftragnehmer_plz",
    "auftragnehmer_city",
    "auftragnehmer_country",
    "notes",
]

# Contract umbrella codes (SU-Scheine principle): all persist to documents_contracts.
CONTRACT_DOC_TYPE_CODES = {
    "contract",
    "werkvertrag",
    "rahmenvertrag",
    "nda",
    "contract_amendment",
    "equipmentliste",
    "ehs_terms",
    "agb_subcontractor",
    "workpackage",
}

CONTRACT_PREFILL_FIELDS = [
    "contract_subtype",
    "contract_number",
    "project_number",
    "contract_date",
    "contract_until",
    "contract_name",
    "signature_status",
    "value_net_euro",
    "value_vat_percent",
    "value_vat_euro",
    "value_gross_euro",
    "auftraggeber_company",
    "auftraggeber_street",
    "auftraggeber_hausnr",
    "auftraggeber_plz",
    "auftraggeber_city",
    "auftraggeber_country",
    "auftragnehmer_company",
    "auftragnehmer_street",
    "auftragnehmer_hausnr",
    "auftragnehmer_plz",
    "auftragnehmer_city",
    "auftragnehmer_country",
    "notes",
]

DOC_TYPE_EXTRACTION_PROMPTS: dict[str, str] = {
    "invoice": (
        "Extrahiere Rechnungsfelder als JSON. Keys: "
        "sender_name,sender_firstname,sender_company,sender_street,sender_hausnr,sender_plz,sender_city,sender_country,sender_email,"
        "recipient_name,recipient_firstname,recipient_company,recipient_street,recipient_hausnr,recipient_city,recipient_plz,recipient_country,"
        "invoice_nr,invoice_date,value_net_euro,value_vat_euro,value_vat_percent,value_gross_euro,tax_exchange,tax_id,confidence_map,missing_required,validation_flags. "
        "Pflicht: Sprache erkennen, Rechnungsnummer und Steuernummer (NIP/USt-IdNr) priorisiert extrahieren. "
        "WICHTIG Betraege: value_gross_euro ist IMMER der Gesamtbetrag (Brutto/Total/Amount Due) in der Rechnungswaehrung. "
        "PLN-Betraege duerfen NICHT als value_gross_euro ausgegeben werden, wenn gleichzeitig EUR vorhanden ist. "
        "Wenn EUR und PLN gleichzeitig vorhanden sind, den EUR-Betrag fuer value_gross_euro nehmen und PLN ignorieren. "
        "value_net_euro = Netto, value_vat_euro = USt/MwSt/VAT-Betrag. "
        "Wenn brutto/netto/ust nicht eindeutig, dann die unsicheren Felder auf null setzen. "
        "tax_exchange auf true setzen, wenn keine USt ausgewiesen ist oder Reverse-Charge/Steuerschuldnerschaft beim Empfaenger gilt, sonst false. "
        "sender_company und recipient_company duerfen KEINE Zahlungsbedingungen, Steuerhinweise oder Fliesstext enthalten "
        "(z.B. Zahlungsart, Zahlungsbedingungen, Ueberweisung, 'Ist verpflichtet ...'). "
        "Wenn kein klarer Firmenname vorhanden ist, sender_company/recipient_company auf null setzen. "
        "recipient_name ist NUR der Nachname einer Person, recipient_firstname ist der Vorname. "
        "Keine Firmennamen oder Steuertexte in recipient_name. "
        "Wenn §13b UStG / Reverse-Charge / Steuerschuldnerschaft erkannt wird: tax_exchange=true, "
        "value_vat_euro=0.00 und value_vat_percent=0.00. "
        "invoice_date ist das Ausstellungs-/Rechnungsdatum und MUSS als YYYY-MM-DD kommen, sonst null. "
        "Erkenne europaeische Zahlen korrekt: Punkt oder Leerzeichen als Tausendertrenner, Komma als Dezimaltrenner. "
        "Beispiele: '6.289,00' => 6289.00, '1 234,56' => 1234.56, '289,00' => 289.00. "
        "Alle Betragsfelder immer als Zahl mit Punkt-Dezimaltrennzeichen und genau 2 Nachkommastellen liefern (z.B. 6289.00), sonst null. "
        "Wenn unsicher: null statt raten."
    ),
    "tax_certificate": (
        "Extrahiere Steuerbescheinigungsdaten als JSON. Keys: "
        "document_number,issuer_name,issue_date,valid_from,valid_until,tax_id,subject_name,subject_company,"
        "confidence_map,missing_required,validation_flags. "
        "Pflicht: tax_id und valid_until so praezise wie moeglich."
    ),
    "other_proof": (
        "Extrahiere Schein/Bescheinigungsdaten als JSON. Keys: "
        "document_number,issuer_name,issue_date,valid_from,valid_until,subject_name,subject_company,"
        "confidence_map,missing_required,validation_flags."
    ),
    "lift_platform_license": (
        "Extrahiere Hebebuehnenschein-Daten als JSON. Keys: "
        "document_number,issuer_name,issue_date,valid_from,subject_name,subject_company,"
        "confidence_map,missing_required,validation_flags. "
        "KEIN valid_until — Hebebuehnenscheine haben kein Ablaufdatum."
    ),
}

REQUIRED_FIELDS_BY_DOC_TYPE: dict[str, list[str]] = {
    "subcontractor_invoice": ["invoice_nr", "invoice_date", "tax_id", "sender_country"],
    "supplier_invoice": ["invoice_nr", "invoice_date", "tax_id", "sender_country"],
    "tax_certificate": ["tax_id", "valid_until", "issuer_name"],
}


def _normalize_document_meta(payload: dict[str, Any] | None) -> dict[str, Any]:
    data = dict(payload or {})
    out: dict[str, Any] = {}
    for key in DOCUMENT_PREFILL_FIELDS:
        value = data.get(key)
        if value is None:
            out[key] = None
            continue
        text_value = str(value).strip()
        out[key] = text_value or None
    return out


# Registry of allowed manual-meta fields per doc-type (used by _patch_document_meta).
# Keys in this dict control what is accepted from the upsert_document_metadata save path.
# Only listed keys survive; unlisted keys (junk) are silently ignored.
# Patch semantics: leer/None = no-op (existing value preserved); non-empty = update.
_TIMESHEET_MANUAL_FIELDS: list[str] = [
    "period_start",
    "period_end",
    "total_hours",
    "hours_total",
    "worker_entity_id",
    "document_subtype",
    "notes",
    # list fields — handled separately in _patch_document_meta
    "lines",
    "employees",
]

_OTHER_MANUAL_FIELDS: list[str] = [
    "title",
    "summary",
    "category_id",
    "document_modified_date",
    "notes",
    # keywords is a list — handled separately in _patch_document_meta
    "keywords",
]

MANUAL_META_FIELDS_BY_DOCTYPE: dict[str, list[str]] = {
    "subcontractor_timesheet": _TIMESHEET_MANUAL_FIELDS,
    "stundenzettel": _TIMESHEET_MANUAL_FIELDS,
    "customer_timesheet": _TIMESHEET_MANUAL_FIELDS,
    "other": _OTHER_MANUAL_FIELDS,
}

# List-type keys in the manual meta stores (need special merge logic).
_LIST_MANUAL_KEYS: frozenset[str] = frozenset({"lines", "keywords", "employees"})


def _allowed_manual_fields(doc_type_code: str) -> list[str]:
    """Return the list of allowed manual-meta field keys for a given doc-type.

    Falls back to the generic schein/document field list for all other types.
    """
    code = str(doc_type_code or "").strip().lower()
    if code in MANUAL_META_FIELDS_BY_DOCTYPE:
        return MANUAL_META_FIELDS_BY_DOCTYPE[code]
    return DOCUMENT_PREFILL_FIELDS


def _patch_document_meta(
    existing: dict[str, Any] | None,
    payload: dict[str, Any],
    doc_type_code: str,
) -> dict[str, Any]:
    """Merge payload into the existing document_meta_manual with patch semantics.

    Rules:
    - Only keys in allowed_manual_fields(doc_type_code) are considered (junk filtered).
    - Scalar: non-empty value after strip -> update; empty/None -> keep existing (no-op).
    - List keys (lines, keywords): non-empty list -> update; empty/None -> keep existing.
    - Existing keys NOT in the payload are preserved unchanged.
    - Never writes None for keys absent from payload.
    """
    out: dict[str, Any] = dict(existing or {})
    allowed = _allowed_manual_fields(doc_type_code)

    for key in allowed:
        if key not in payload:
            continue
        incoming = payload[key]

        if key in _LIST_MANUAL_KEYS:
            if isinstance(incoming, list) and incoming:
                out[key] = incoming
            # else: keep existing
        else:
            if incoming is None:
                continue
            text = str(incoming).strip()
            if text:
                out[key] = text
            # else: keep existing (leer = no-op)

    return out


def _coerce_date(value: Any) -> date | None:
    text_value = str(value or "").strip()
    if not text_value:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text_value, fmt).date()
        except Exception:
            continue
    try:
        return date.fromisoformat(text_value)
    except Exception:
        return None


def _doc_prompt_group(doc_type_code: str | None) -> str:
    code = str(doc_type_code or "").strip()
    if code in INVOICE_CLASSIFICATIONS:
        return "invoice"
    if code == "tax_certificate":
        return "tax_certificate"
    if code == "lift_platform_license":
        return "lift_platform_license"
    return "other_proof"


def _validate_extracted_fields(*, doc_type_code: str | None, fields: dict[str, Any]) -> tuple[list[str], list[str]]:
    required = REQUIRED_FIELDS_BY_DOC_TYPE.get(str(doc_type_code or "").strip(), [])
    missing = [key for key in required if not str(fields.get(key) or "").strip()]
    flags: list[str] = []
    tax_id = str(fields.get("tax_id") or "").strip()
    if tax_id and not re.search(r"[A-Z]{0,2}\s*\d{8,14}", tax_id, flags=re.I):
        flags.append("tax_id_format_suspicious")
    invoice_nr = str(fields.get("invoice_nr") or "").strip()
    if invoice_nr and len(invoice_nr) < 3:
        flags.append("invoice_nr_too_short")
    return missing, flags


def _llm_extract_by_doc_type(
    *,
    text: str,
    attachment_name: str | None,
    doc_type_code: str | None,
    context: dict[str, Any] | None = None,
    prompt_override: str | None = None,
) -> dict[str, Any]:
    blob = _clean_invoice_text(text)
    if not blob or not settings.openai_api_key:
        return {"fields": {}, "confidence": {}, "missing_required": [], "validation_flags": [], "raw": None}
    group = _doc_prompt_group(doc_type_code)
    prompt = prompt_override or DOC_TYPE_EXTRACTION_PROMPTS.get(group) or DOC_TYPE_EXTRACTION_PROMPTS["other_proof"]
    context_json = json.dumps(context or {}, ensure_ascii=False)[:2000]
    try:
        resp = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.openai_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.openai_model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": "Du bist ein praeziser Belegdaten-Extraktor mit striktem JSON-Output."},
                    {
                        "role": "user",
                        "content": (
                            f"Datei: {attachment_name or 'unknown'}\n"
                            f"Dokumenttyp: {doc_type_code or 'unknown'}\n"
                            f"Kontext: {context_json}\n"
                            f"{prompt}\n\nText:\n{blob[:12000]}"
                        ),
                    },
                ],
            },
            timeout=90,
        )
        if resp.status_code >= 400:
            return {"fields": {}, "confidence": {}, "missing_required": [], "validation_flags": [], "raw": {"error": f"openai_{resp.status_code}"}}
        parsed = json.loads(resp.json()["choices"][0]["message"]["content"])
    except Exception as exc:  # noqa: BLE001
        return {"fields": {}, "confidence": {}, "missing_required": [], "validation_flags": [], "raw": {"error": str(exc)[:200]}}

    fields = {str(k): v for k, v in (parsed.items() if isinstance(parsed, dict) else []) if k not in {"confidence_map", "missing_required", "validation_flags"}}
    confidence_raw = parsed.get("confidence_map") if isinstance(parsed, dict) else {}
    confidence: dict[str, float] = {}
    if isinstance(confidence_raw, dict):
        for key, value in confidence_raw.items():
            try:
                confidence[str(key)] = max(0.0, min(1.0, float(value)))
            except Exception:
                confidence[str(key)] = 0.0
    missing, extra_flags = _validate_extracted_fields(doc_type_code=doc_type_code, fields=fields)
    missing_required = list(parsed.get("missing_required") or []) if isinstance(parsed, dict) else []
    validation_flags = list(parsed.get("validation_flags") or []) if isinstance(parsed, dict) else []
    for key in missing:
        if key not in missing_required:
            missing_required.append(key)
    for flag in extra_flags:
        if flag not in validation_flags:
            validation_flags.append(flag)
    return {
        "fields": fields,
        "confidence": confidence,
        "missing_required": missing_required,
        "validation_flags": validation_flags,
        "raw": parsed,
    }


def _order_bucket_for(direction: str | None, sender_type: str | None) -> str:
    """Storage/UX bucket: subunternehmer for outgoing, kunde for incoming."""
    if str(sender_type or "").strip().lower() == "subunternehmer":
        return "subunternehmer"
    if str(direction or "").strip().lower() == "sent":
        return "subunternehmer"
    return "kunde"


def build_attachment_order_preview(item: MailStageItem, attachment: MailStageAttachment) -> dict[str, Any]:
    """Standalone Bestellung preview (invoice-derived, with position lines).

    Reads the DB-resolved ``order_extraction`` persisted during analysis (direction,
    numbers, amounts, party blocks, lines) and overlays manual edits. Falls back to a
    live matcher call if the blob is missing (e.g. attachment scanned before this fix).
    """
    features = dict(attachment.extracted_features or {})
    manual = dict(features.get("order_meta_manual") or {})
    extraction = features.get("order_extraction") if isinstance(features.get("order_extraction"), dict) else {}
    if not extraction:
        try:
            from sqlalchemy.orm import object_session

            _db = object_session(item)
            _accepted = _attachment_matcher_accepted_fields(
                item=item, att=attachment, doc_type_code="purchase_order", db=_db
            )
            extraction = {
                key: _accepted.get(key)
                for key in (
                    "order_number", "project_number", "contract_number", "order_date",
                    "service_period_start", "service_period_end",
                    "value_net_euro", "value_vat_percent", "value_vat_euro", "value_gross_euro",
                    "direction", "sender_type", "sender_reference_id", "mandant_id",
                    "construction_site_id",
                    "auftraggeber_company", "auftraggeber_street", "auftraggeber_hausnr",
                    "auftraggeber_plz", "auftraggeber_city", "auftraggeber_country",
                    "auftragnehmer_company", "auftragnehmer_street", "auftragnehmer_hausnr",
                    "auftragnehmer_plz", "auftragnehmer_city", "auftragnehmer_country",
                )
            }
            extraction["lines"] = _accepted.get("lines") if isinstance(_accepted.get("lines"), list) else []
        except Exception:
            extraction = {}

    def _pick(key: str) -> Any:
        if manual.get(key) is not None and str(manual.get(key)).strip() != "":
            return manual.get(key)
        return extraction.get(key)

    prefill = {key: _pick(key) for key in ORDER_PREFILL_FIELDS}
    normalized = {
        key: (str(value).strip() or None) if value is not None else None
        for key, value in prefill.items()
    }
    fillable_fields = [key for key in ORDER_PREFILL_FIELDS if str(normalized.get(key) or "").strip()]

    manual_lines = manual.get("lines") if isinstance(manual.get("lines"), list) else None
    extraction_lines = extraction.get("lines") if isinstance(extraction.get("lines"), list) else []
    lines = manual_lines if manual_lines is not None else extraction_lines

    direction = manual.get("direction") or extraction.get("direction")
    sender_type = extraction.get("sender_type")
    bucket = _order_bucket_for(direction, sender_type)

    typed_extract = features.get("typed_extraction") if isinstance(features.get("typed_extraction"), dict) else {}
    return {
        "prefill": normalized,
        "fillable_fields": fillable_fields,
        "fillable_count": len(fillable_fields),
        "fillable_total": len(ORDER_PREFILL_FIELDS),
        "language_detected": features.get("language_detected"),
        "doc_type_confidence": features.get("doc_type_confidence"),
        "required_missing": list(typed_extract.get("missing_required") or features.get("required_missing") or []),
        "validation_flags": list(typed_extract.get("validation_flags") or features.get("validation_flags") or []),
        "direction": direction,
        "bucket": bucket,
        "sender_type": sender_type,
        "sender_reference_id": extraction.get("sender_reference_id"),
        "mandant_id": extraction.get("mandant_id"),
        "construction_site_id": extraction.get("construction_site_id"),
        "lines": lines or [],
    }


def _contract_bucket_for(party_bucket: str | None, sender_type: str | None) -> str:
    """Storage/UX bucket: contractors for ASKB->Subunternehmer, customers otherwise."""
    if str(party_bucket or "").strip().lower() == "contractors":
        return "contractors"
    if str(sender_type or "").strip().lower() == "subunternehmer":
        return "contractors"
    return "customers"


def _resolve_contract_hierarchy_hint(db: Session, *, accepted: dict[str, Any]) -> dict[str, Any]:
    """For an amendment, suggest the parent contract (shared project/contract number)."""
    if str(accepted.get("contract_subtype") or "") != "contract_amendment":
        return {}
    try:
        from app.services.matchers.commit_contract import _find_parent_contract

        parent = _find_parent_contract(
            db,
            project_number=accepted.get("project_number"),
            contract_number=accepted.get("contract_number"),
            exclude_id=None,
        )
    except Exception:
        return {}
    if parent is None:
        return {}
    return {
        "parent_contract_id": str(parent.id),
        "parent_contract_hint": str(parent.contract_name or parent.contract_number or parent.project_number or parent.id),
    }


def build_attachment_contract_preview(item: MailStageItem, attachment: MailStageAttachment) -> dict[str, Any]:
    """Standalone contract preview (SU-Scheine principle, no position lines).

    Reads the DB-resolved ``contract_extraction`` persisted during analysis (subtype,
    numbers, parties+DB fill, signature status, hierarchy suggestion) and overlays
    manual edits. Falls back to a live matcher call if the blob is missing.
    """
    features = dict(attachment.extracted_features or {})
    manual = dict(features.get("contract_meta_manual") or {})
    extraction = features.get("contract_extraction") if isinstance(features.get("contract_extraction"), dict) else {}
    if not extraction:
        try:
            from sqlalchemy.orm import object_session

            _db = object_session(item)
            _code = _effective_doc_type_code(
                str(
                    attachment.extracted_classification
                    or features.get("classification_hint")
                    or item.classification_type
                    or ""
                ).strip()
            )
            if _code in CONTRACT_DOC_TYPE_CODES:
                from app.services.doc_type_registry import resolve_matcher_code

                _route_code = resolve_matcher_code(_code) or _code
                _accepted = _attachment_matcher_accepted_fields(
                    item=item, att=attachment, doc_type_code=_route_code, db=_db
                )
                extraction = {
                    key: _accepted.get(key)
                    for key in (
                        "contract_subtype", "contract_number", "project_number",
                        "contract_date", "contract_until", "contract_name",
                        "signature_status", "signature_source", "party_bucket",
                        "value_net_euro", "value_vat_percent", "value_vat_euro", "value_gross_euro",
                        "sender_type", "sender_reference_id", "mandant_id",
                        "auftraggeber_company", "auftraggeber_street", "auftraggeber_hausnr",
                        "auftraggeber_plz", "auftraggeber_city", "auftraggeber_country",
                        "auftragnehmer_company", "auftragnehmer_street", "auftragnehmer_hausnr",
                        "auftragnehmer_plz", "auftragnehmer_city", "auftragnehmer_country",
                    )
                }
        except Exception:
            extraction = {}

    def _pick(key: str) -> Any:
        if manual.get(key) is not None and str(manual.get(key)).strip() != "":
            return manual.get(key)
        return extraction.get(key)

    prefill = {key: _pick(key) for key in CONTRACT_PREFILL_FIELDS}
    normalized = {
        key: (str(value).strip() or None) if value is not None else None
        for key, value in prefill.items()
    }
    # Map full document text into the prefill so the read-only Volltext fields are populated.
    # The OCR/translation pipeline stores text under invoice_text_german / invoices_text_original
    # regardless of document type. Mirror them into the contract-form keys.
    _text_de = str(
        features.get("invoice_text_german")
        or features.get("translation_text_de")
        or ""
    ).strip()
    _text_orig = str(features.get("invoices_text_original") or "").strip()
    if _text_de:
        normalized["document_text_german"] = _text_de
    if _text_orig:
        normalized["document_text_original"] = _text_orig

    _all_prefill_keys = [*CONTRACT_PREFILL_FIELDS, "document_text_german", "document_text_original"]
    fillable_fields = [key for key in _all_prefill_keys if str(normalized.get(key) or "").strip()]

    subtype = manual.get("contract_subtype") or extraction.get("contract_subtype")
    party_bucket = extraction.get("party_bucket")
    sender_type = extraction.get("sender_type")
    bucket = _contract_bucket_for(party_bucket, sender_type)
    signature_status = manual.get("signature_status") or extraction.get("signature_status")

    has_identifier = bool(
        str(normalized.get("contract_number") or "").strip()
        or str(normalized.get("project_number") or "").strip()
    )
    blocking_reasons: list[str] = []
    if not str(subtype or "").strip():
        blocking_reasons.append("contract_subtype_required")
    if not has_identifier:
        blocking_reasons.append("contract_or_project_number_required")

    typed_extract = features.get("typed_extraction") if isinstance(features.get("typed_extraction"), dict) else {}
    return {
        "prefill": normalized,
        "fillable_fields": fillable_fields,
        "fillable_count": len(fillable_fields),
        "fillable_total": len(_all_prefill_keys),
        "language_detected": features.get("language_detected"),
        "doc_type_confidence": features.get("doc_type_confidence"),
        "required_missing": list(typed_extract.get("missing_required") or features.get("required_missing") or []),
        "validation_flags": list(typed_extract.get("validation_flags") or features.get("validation_flags") or []),
        "contract_subtype": subtype,
        "signature_status": signature_status,
        "signature_source": extraction.get("signature_source"),
        "party_bucket": party_bucket,
        "bucket": bucket,
        "sender_type": sender_type,
        "sender_reference_id": extraction.get("sender_reference_id"),
        "mandant_id": extraction.get("mandant_id"),
        "parent_contract_id": extraction.get("parent_contract_id"),
        "parent_contract_hint": extraction.get("parent_contract_hint"),
        "commit_eligible": not blocking_reasons,
        "blocking_reasons": blocking_reasons,
    }


def build_attachment_document_preview(item: MailStageItem, attachment: MailStageAttachment) -> dict[str, Any]:
    features = dict(attachment.extracted_features or {})
    manual = dict(features.get("document_meta_manual") or {})
    typed_extract = features.get("typed_extraction") if isinstance(features.get("typed_extraction"), dict) else {}
    typed_fields = typed_extract.get("fields") if isinstance(typed_extract, dict) else {}
    doc_type = _effective_doc_type_code(
        str(
            attachment.extracted_classification
            or features.get("classification_hint")
            or item.classification_type
            or ""
        ).strip()
    )
    if doc_type == "purchase_order":
        return build_attachment_order_preview(item, attachment)
    if doc_type in CONTRACT_DOC_TYPE_CODES:
        return build_attachment_contract_preview(item, attachment)

    if doc_type in _TIMESHEET_HINT_CODES:
        # Normalise legacy codes (timesheet, …) to canonical code
        # so the matcher and prefill builder use the right extractor branch.
        _ts_canonical = CLASSIFICATION_TO_DOC_TYPE.get(doc_type, doc_type)
        if _ts_canonical not in {"subcontractor_timesheet", "customer_timesheet", "stundenzettel"}:
            _ts_canonical = "stundenzettel"
        accepted: dict[str, Any] = {}
        try:
            accepted = _attachment_matcher_accepted_fields(
                item=item,
                att=attachment,
                doc_type_code=_ts_canonical,
                db=None,
            )
        except Exception:
            accepted = {}
        lines = accepted.get("lines") if isinstance(accepted.get("lines"), list) else []
        hours_total = accepted.get("hours_total")
        if hours_total is None and lines:
            try:
                hours_total = sum(float(line.get("stunden_arbeitszeit") or 0) for line in lines if isinstance(line, dict))
            except (TypeError, ValueError):
                hours_total = None
        worker_name = accepted.get("worker_name")
        if not worker_name and lines:
            for line in lines:
                if isinstance(line, dict) and str(line.get("subunternehmer_name") or "").strip():
                    worker_name = str(line.get("subunternehmer_name")).strip()
                    break
        prefill = {
            "period_start": manual.get("period_start") or accepted.get("period_start"),
            "period_end": manual.get("period_end") or accepted.get("period_end"),
            "total_hours": manual.get("total_hours") or hours_total,
            "worker_name": manual.get("worker_name") or worker_name,
            "notes": manual.get("notes"),
        }
        normalized = {
            key: (str(prefill.get(key)).strip() or None) if prefill.get(key) is not None else None
            for key in TIMESHEET_PREFILL_FIELDS
        }
        fillable_fields = [key for key in TIMESHEET_PREFILL_FIELDS if str(normalized.get(key) or "").strip()]
        # DB-resolved subtype/lines/worker data persisted during analysis (db-backed),
        # falling back to the on-demand (db-less) accepted fields.
        ts_extraction = features.get("timesheet_extraction") if isinstance(features.get("timesheet_extraction"), dict) else {}
        ts_lines = ts_extraction.get("lines") if isinstance(ts_extraction.get("lines"), list) else lines
        manual_lines = manual.get("lines") if isinstance(manual.get("lines"), list) else None
        return {
            "prefill": normalized,
            "fillable_fields": fillable_fields,
            "fillable_count": len(fillable_fields),
            "fillable_total": len(TIMESHEET_PREFILL_FIELDS),
            "language_detected": features.get("language_detected"),
            "doc_type_confidence": features.get("doc_type_confidence"),
            "required_missing": list(typed_extract.get("missing_required") or features.get("required_missing") or []),
            "validation_flags": list(typed_extract.get("validation_flags") or features.get("validation_flags") or []),
            "document_subtype": ts_extraction.get("document_subtype"),
            "lines": manual_lines if manual_lines is not None else (ts_lines or []),
            "worker_matches": ts_extraction.get("worker_matches") or [],
            "worker_entity_id": manual.get("worker_entity_id") or ts_extraction.get("worker_entity_id"),
            "needs_vision": bool(ts_extraction.get("needs_vision")),
            "extraction_quality": ts_extraction.get("extraction_quality"),
            "page_index": ts_extraction.get("page_index"),
            "page_count": ts_extraction.get("page_count"),
            "document_group_id": ts_extraction.get("document_group_id"),
            "employees": ts_extraction.get("employees") or [],
        }

    # Live fallback for schein types (A1, Stapler, Welder, Insurance, …).
    # If the document was previously misclassified (e.g. as invoice), the
    # schein-specific fields (valid_from, valid_until, issuer_name, …) were
    # never written into extracted_features.  Run evaluate_for_doctype live
    # and merge the result back into features so the prefill dict below picks
    # them up.  item is still available here (not yet deleted).
    if doc_type in SU_SCHEINE_DOC_CODES:
        _cached_vals = (
            features.get("valid_from"),
            features.get("valid_until"),
            features.get("issue_date"),
            features.get("document_number"),
        )
        if not any(str(v or "").strip() for v in _cached_vals):
            try:
                from sqlalchemy.orm.session import object_session

                _schein_db = object_session(attachment)
                _live = _attachment_matcher_accepted_fields(
                    item=item,
                    att=attachment,
                    doc_type_code=doc_type,
                    db=_schein_db,
                )
                for _k in ("valid_from", "valid_until", "issue_date", "document_number", "issuer_name"):
                    if str(_live.get(_k) or "").strip():
                        features[_k] = _live[_k]
            except Exception:
                pass

    del item
    # Keep the features dict that may have been enriched by the live schein
    # fallback above; only re-read from the ORM column when no enrichment happened.
    if not any(str(features.get(k) or "").strip() for k in ("valid_from", "valid_until", "issue_date", "document_number")):
        features = dict(attachment.extracted_features or {})
    manual = dict(features.get("document_meta_manual") or {})
    typed_extract = features.get("typed_extraction") if isinstance(features.get("typed_extraction"), dict) else {}
    typed_fields = typed_extract.get("fields") if isinstance(typed_extract, dict) else {}
    prefill = {
        "document_number": manual.get("document_number") or (typed_fields.get("document_number") if isinstance(typed_fields, dict) else None) or features.get("document_number"),
        "issuer_name": manual.get("issuer_name") or (typed_fields.get("issuer_name") if isinstance(typed_fields, dict) else None) or features.get("issuer_name"),
        "issue_date": manual.get("issue_date") or (typed_fields.get("issue_date") if isinstance(typed_fields, dict) else None) or features.get("issue_date"),
        "valid_from": manual.get("valid_from") or (typed_fields.get("valid_from") if isinstance(typed_fields, dict) else None) or features.get("valid_from"),
        "valid_until": manual.get("valid_until") or (typed_fields.get("valid_until") if isinstance(typed_fields, dict) else None) or features.get("valid_until") or features.get("expiry_date"),
        "notes": manual.get("notes"),
    }
    normalized = _normalize_document_meta(prefill)
    from app.services.matchers.subscheine_bool import DOC_TYPE_CODES_NO_EXPIRY

    if doc_type in DOC_TYPE_CODES_NO_EXPIRY:
        normalized["valid_until"] = None
    fillable_fields = [key for key in DOCUMENT_PREFILL_FIELDS if str(normalized.get(key) or "").strip()]
    return {
        "prefill": normalized,
        "fillable_fields": fillable_fields,
        "fillable_count": len(fillable_fields),
        "fillable_total": len(DOCUMENT_PREFILL_FIELDS),
        "language_detected": features.get("language_detected"),
        "doc_type_confidence": features.get("doc_type_confidence"),
        "required_missing": list(typed_extract.get("missing_required") or features.get("required_missing") or []),
        "validation_flags": list(typed_extract.get("validation_flags") or features.get("validation_flags") or []),
    }


def _llm_invoice_second_pass(
    text: str,
    attachment_name: str | None = None,
    *,
    currency: str = "EUR",
) -> dict[str, Any]:
    from app.services.matchers.heuristic_engine import INVOICE_AUTO_FIELDS

    currency_code = str(currency or "EUR").strip().upper() or "EUR"
    prompt_override = None
    if currency_code == "PLN":
        prompt_override = (
            "Extrahiere Rechnungsfelder als JSON. Keys: "
            "invoice_nr,invoice_date,value_net_euro,value_vat_euro,value_vat_percent,value_gross_euro,tax_exchange,tax_id,confidence_map,missing_required,validation_flags. "
            "Waehrung ist PLN. value_gross_euro ist der PLN-Gesamtbetrag (Brutto/Total/kwota do zaplaty). "
            "EUR-Betraege auf derselben Rechnung ignorieren. "
            "value_net_euro = Netto PLN, value_vat_euro = USt/VAT PLN. "
            "Alle Betragsfelder als Zahl mit Punkt-Dezimaltrennzeichen und 2 Nachkommastellen."
        )
    out = _llm_extract_by_doc_type(
        text=text,
        attachment_name=attachment_name,
        doc_type_code="subcontractor_invoice",
        prompt_override=prompt_override,
    )
    fields = dict(out.get("fields") or {})
    normalized: dict[str, Any] = {}
    confidence = dict(out.get("confidence") or {})
    for key in INVOICE_AUTO_FIELDS:
        value = fields.get(key)
        if value in ("", "null"):
            value = None
        if key == "invoice_date" and value is not None:
            parsed = _coerce_date(value)
            value = parsed.isoformat() if parsed else None
        if key in {"value_net_euro", "value_vat_euro", "value_gross_euro", "value_vat_percent"}:
            value = _normalize_value_euro(value)
        if key == "tax_exchange" and value is not None:
            value = bool(value)
        normalized[key] = value
        if key not in confidence:
            confidence[key] = 0.0
    filtered_confidence = {k: confidence.get(k, 0.0) for k in INVOICE_AUTO_FIELDS}
    return {
        "fields": normalized,
        "confidence": filtered_confidence,
        "missing_required": out.get("missing_required") or [],
        "validation_flags": out.get("validation_flags") or [],
        "raw": out.get("raw"),
    }


def _invoice_auto_fields_need_llm(features: dict[str, Any]) -> bool:
    """Return True when any invoice auto field is still empty after bool/heuristics."""
    typed = dict((features.get("typed_extraction") or {}).get("fields") or {})
    auto_snapshot = {
        "invoice_nr": features.get("invoice_no"),
        "invoice_date": features.get("invoice_date_hint"),
        "tax_id": typed.get("tax_id") or features.get("tax_id_hint"),
        "value_net_euro": features.get("amount_net_hint"),
        "value_vat_euro": features.get("amount_vat_hint"),
        "value_vat_percent": features.get("amount_vat_percent_hint"),
        "value_gross_euro": features.get("amount_gross_hint") or features.get("amount_hint"),
        "tax_exchange": features.get("tax_exchange_hint"),
    }
    for key in INVOICE_AUTO_EXTRACTION_FIELDS:
        typed_val = typed.get(key)
        snap_val = auto_snapshot.get(key)
        if _has_prefill_value(typed_val) or _has_prefill_value(snap_val):
            continue
        return True
    return False


def _has_prefill_value(value: Any) -> bool:
    if isinstance(value, bool):
        return True
    if value is None:
        return False
    return str(value).strip() != ""


def _extract_invoice_date_hint_with_reason(text: str | None) -> tuple[str | None, str | None, bool]:
    evidence = extract_invoice_date_with_evidence(text)
    return evidence["value"], evidence["reason_code"], bool(evidence["ambiguous"])


def _extract_invoice_date_hint(text: str | None) -> str | None:
    return extract_invoice_date_with_evidence(text)["value"]


def _field_validation_state(field: str, value: Any, source: str, confidence: float) -> str:
    text = str(value or "").strip()
    if not text:
        return "empty"
    if field.endswith("_email") and "@" not in text:
        return "invalid"
    if field in {"value_net_euro", "value_vat_euro", "value_vat_percent", "value_gross_euro"}:
        if _parse_euro_decimal(text) is None:
            return "invalid"
    if field == "invoice_date" and _coerce_date(text) is None:
        return "invalid"
    if field == "tax_exchange" and not isinstance(value, bool):
        return "invalid"
    if source == "llm" and confidence < 0.6:
        return "needs_review"
    return "filled"


def _clean_invoice_text(text: str | None) -> str:
    blob = str(text or "")
    blob = blob.replace("**", "")
    blob = re.sub(r"\r\n?", "\n", blob)
    return blob.strip()


def _extract_best_invoice_amount(text: str | None, *, db=None) -> str | None:
    return _extract_best_invoice_amount_impl(text, db=db)


def _extract_invoice_amount_breakdown(text: str | None, *, preferred_currency: str | None = None, db=None) -> dict[str, Any]:
    return _extract_invoice_amount_breakdown_impl(
        text,
        preferred_currency=preferred_currency,
        db=db,
    )


def _extract_total_for_currency(text: str | None, currency: str, *, db=None) -> str | None:
    return _extract_total_for_currency_impl(text, currency, db=db)


def _looks_person_name_line(value: str | None) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    if any(ch.isdigit() for ch in text):
        return False
    parts = [p for p in re.split(r"\s+", text) if p]
    if len(parts) < 2 or len(parts) > 4:
        return False
    blocked = ("gmbh", "sp.", "spolka", "ug", "ag", "service", "anlagenservice", "firma", "steuer", "rechnung")
    low = text.lower()
    if any(token in low for token in blocked):
        return False
    return True


def _prefer_mandant_recipient_fields(item: MailStageItem, prefill: dict[str, Any]) -> dict[str, Any]:
    out = dict(prefill or {})
    if str(item.entity_kind or "").strip() != "mandant":
        return out
    mandant = None
    item_session = object_session(item)
    prematch_id = str(item.prematch_entity_id or "").strip()
    if item_session is not None and prematch_id and re.fullmatch(r"[0-9a-fA-F-]{36}", prematch_id):
        mandant = item_session.get(Mandant, UUID(prematch_id))
    mandant_label = str((mandant.company_name if mandant else item.prematch_label) or "").strip()
    recipient_company = str(out.get("recipient_company") or "").strip()
    if mandant_label:
        out["recipient_company"] = mandant_label
    if mandant is not None:
        if mandant.street:
            out["recipient_street"] = mandant.street
        if mandant.house_number:
            out["recipient_hausnr"] = mandant.house_number
        if mandant.postal_code:
            out["recipient_plz"] = mandant.postal_code
        if mandant.city:
            out["recipient_city"] = mandant.city
        if mandant.country:
            out["recipient_country"] = mandant.country
    recipient_name = str(out.get("recipient_name") or "").strip()
    if recipient_name and (
        _sanitize_company_candidate(recipient_name) == _sanitize_company_candidate(out.get("recipient_company"))
        or not _looks_person_name_line(recipient_name)
    ):
        out["recipient_name"] = None
        out["recipient_firstname"] = None
    return out


def _recipient_person_in_invoice_text(text: str | None, *, last_name: str | None, first_name: str | None = None) -> bool:
    blob_norm = _normalize(_clean_invoice_text(text))
    if not blob_norm:
        return False
    last_norm = _normalize(str(last_name or ""))
    if not last_norm:
        return False
    first_norm = _normalize(str(first_name or ""))
    full_norm = f"{first_norm}{last_norm}" if first_norm and last_norm else last_norm
    if full_norm and full_norm in blob_norm:
        return True
    return last_norm in blob_norm


def _strip_recipient_person_unless_in_invoice_text(prefill: dict[str, Any], text: str | None) -> dict[str, Any]:
    out = dict(prefill or {})
    last = str(out.get("recipient_name") or "").strip()
    first = str(out.get("recipient_firstname") or "").strip()
    if last and not _recipient_person_in_invoice_text(text, last_name=last, first_name=first):
        out["recipient_name"] = None
        out["recipient_firstname"] = None
    elif first and not _recipient_person_in_invoice_text(text, last_name=first):
        out["recipient_firstname"] = None
    return out


def _find_best_mandant_recipient_match(
    *,
    item: MailStageItem,
    text_for_parsing: str,
    prefill: dict[str, Any],
) -> tuple[Mandant | None, dict[str, Any]]:
    session = object_session(item)
    if session is None:
        return None, {"score": 0, "reasons": []}
    try:
        cache_key = id(session)
        cached = _MANDANT_UNIVERSE_CACHE.get(cache_key)
        if cached is None:
            mandants = session.execute(select(Mandant).where(Mandant.deleted_at.is_(None))).scalars().all()
            contacts = session.execute(select(MandantContact).where(MandantContact.deleted_at.is_(None))).scalars().all()
            _MANDANT_UNIVERSE_CACHE[cache_key] = (mandants, contacts)
        else:
            mandants, contacts = cached
        if not mandants:
            return None, {"score": 0, "reasons": []}
    except Exception:
        # Never break invoice preview/list rendering due to mandant lookup issues.
        return None, {"score": 0, "reasons": []}
    contacts_by_mandant: dict[str, list[MandantContact]] = {}
    for contact in contacts:
        mid = str(contact.mandant_id or "").strip()
        if not mid:
            continue
        contacts_by_mandant.setdefault(mid, []).append(contact)

    recipient_company_norm = _normalize(str(prefill.get("recipient_company") or ""))
    recipient_name_norm = _normalize(str(prefill.get("recipient_name") or ""))
    recipient_first_norm = _normalize(str(prefill.get("recipient_firstname") or ""))
    text_blob = " ".join(
        [
            str(text_for_parsing or ""),
            str(prefill.get("recipient_company") or ""),
            str(prefill.get("recipient_street") or ""),
            str(prefill.get("recipient_hausnr") or ""),
            str(prefill.get("recipient_plz") or ""),
            str(prefill.get("recipient_city") or ""),
            str(prefill.get("recipient_name") or ""),
            str(prefill.get("recipient_firstname") or ""),
        ]
    )
    blob_norm = _normalize(text_blob)
    if not blob_norm:
        return None, {"score": 0, "reasons": []}

    best_mandant: Mandant | None = None
    best_score = 0
    best_anchor = False
    best_reasons: list[str] = []

    for mandant in mandants:
        score = 0
        anchor = False
        reasons: list[str] = []
        company_norm = _normalize(mandant.company_name)
        if company_norm and company_norm in blob_norm:
            score += 5
            anchor = True
            reasons.append("company")
        if company_norm and recipient_company_norm and company_norm == recipient_company_norm:
            score += 4
            anchor = True
            reasons.append("recipient_company_exact")
        street_norm = _normalize(mandant.street)
        if street_norm and street_norm in blob_norm:
            score += 2
            anchor = True
            reasons.append("street")
        house = str(mandant.house_number or "").strip()
        if house and _normalize(house) in blob_norm:
            score += 1
            reasons.append("house_number")
        plz = str(mandant.postal_code or "").strip()
        if plz and _normalize(plz) in blob_norm:
            score += 2
            anchor = True
            reasons.append("postal_code")
        city_norm = _normalize(mandant.city)
        if city_norm and city_norm in blob_norm:
            score += 1
            reasons.append("city")
        country_norm = _normalize(mandant.country)
        if country_norm and country_norm in blob_norm:
            score += 1
            reasons.append("country")

        for contact in contacts_by_mandant.get(str(mandant.id), []):
            first_norm = _normalize(contact.first_name)
            last_norm = _normalize(contact.last_name)
            full_norm = f"{first_norm}{last_norm}" if first_norm and last_norm else ""
            if full_norm and full_norm in blob_norm:
                score += 2
                anchor = True
                reasons.append("contact_full_name")
                break
            if last_norm and last_norm in blob_norm and recipient_name_norm == last_norm:
                score += 2
                reasons.append("contact_last_name")
                if first_norm and recipient_first_norm == first_norm:
                    score += 1
                    reasons.append("contact_first_name")
                break

        if anchor and (score > best_score or (score == best_score and best_mandant is None)):
            best_mandant = mandant
            best_score = score
            best_anchor = anchor
            best_reasons = reasons

    if not best_mandant or not best_anchor or best_score < 4:
        return None, {"score": best_score, "reasons": best_reasons}
    return best_mandant, {"score": best_score, "reasons": best_reasons}


def _is_batch_invoice_forward_item(item: MailStageItem) -> bool:
    return bool(dict(item.matching_reasons or {}).get("batch_invoice_forward"))


def resolve_invoice_direction_context(
    item: MailStageItem,
    attachment: MailStageAttachment,
    *,
    party_fields: dict[str, Any] | None,
    doc_type_code: str,
) -> dict[str, Any]:
    """Attachment-scoped invoice direction; batch SU forwards stay incoming despite sent mail."""
    reasons: list[str] = []
    code = _effective_doc_type_code(doc_type_code or "")
    batch_forward = _is_batch_invoice_forward_item(item)
    direction = _stage_item_direction(item)
    if batch_forward or (direction == "sent" and code == "subcontractor_invoice"):
        reasons.append("batch_forward_incoming_subcontractor")
        return {"invoice_type": "incoming", "doc_type_code": code or "subcontractor_invoice", "reasons": reasons}
    if code == "ausgangsrechnung" or (direction == "sent" and code in {"supplier_invoice"}):
        reasons.append("sent_outgoing_invoice")
        return {"invoice_type": "outgoing", "doc_type_code": code, "reasons": reasons}
    if str(item.entity_kind or "").strip() == "mandant" and direction == "sent":
        reasons.append("mandant_sent_outgoing")
        return {"invoice_type": "outgoing", "doc_type_code": code, "reasons": reasons}
    reasons.append("default_incoming")
    return {"invoice_type": "incoming", "doc_type_code": code, "reasons": reasons}


def _resolve_invoice_type(
    *,
    item: MailStageItem,
    sender_type: str,
    attachment: MailStageAttachment | None = None,
    party_fields: dict[str, Any] | None = None,
    doc_type_code: str | None = None,
) -> str:
    if attachment is not None and doc_type_code:
        ctx = resolve_invoice_direction_context(
            item,
            attachment,
            party_fields=party_fields,
            doc_type_code=doc_type_code,
        )
        return str(ctx.get("invoice_type") or "incoming")
    if sender_type == "mandant" or _stage_item_direction(item) == "sent":
        return "outgoing"
    return "incoming"


def _infer_invoice_sender_country(
    *,
    text: str | None,
    sender_email: str | None,
    sender_company: str | None,
    sender_city: str | None,
) -> str:
    blob = " ".join(
        [
            str(text or ""),
            str(sender_email or ""),
            str(sender_company or ""),
            str(sender_city or ""),
        ]
    ).lower()
    if re.search(r"\bpl\d{8,14}\b", blob, flags=re.I):
        return "Polen"
    if re.search(r"\b\d{2}-\d{3}\b", blob):
        return "Polen"
    if any(token in blob for token in (".pl", "polska", "poland", "nip", "regon", "warszawa", "wroclaw", "krakow", "poznan", "lodz", "slask")):
        return "Polen"
    return "Deutschland"


def _enrich_invoice_nr_from_siblings(
    db: Session,
    *,
    item: MailStageItem,
    attachment: MailStageAttachment,
    prefill: dict[str, Any],
) -> dict[str, Any]:
    if _has_prefill_value(prefill.get("invoice_nr")):
        return prefill
    siblings = list_stage_attachments(db, item_id=item.id)
    for sibling in siblings:
        if sibling.id == attachment.id:
            continue
        sib_code = _effective_doc_type_code(_attachment_classification_code(sibling, item))
        if sib_code not in INVOICE_CLASSIFICATIONS:
            continue
        sib_features = dict(sibling.extracted_features or {})
        sib_cached = dict(sib_features.get("invoice_preview_cached") or {})
        sib_prefill = dict(sib_cached.get("prefill") or {})
        nr = sib_prefill.get("invoice_nr") or sib_features.get("invoice_no")
        if _has_prefill_value(nr):
            prefill["invoice_nr"] = nr
            return prefill
        name = str(sibling.attachment_name or "")
        name_match = re.search(r"rg[-_]?nr[-_]?([0-9]+[-0-9]+)", name, flags=re.I)
        if name_match:
            prefill["invoice_nr"] = name_match.group(1).replace("_", "-")
            return prefill
    return prefill


def build_attachment_invoice_attachment_preview(
    item: MailStageItem,
    attachment: MailStageAttachment,
    *,
    db: Session | None = None,
) -> dict[str, Any]:
    features = attachment.extracted_features or {}
    text_for_parsing = str(features.get("translation_text_de") or attachment.ocr_text or "")
    from app.services.matchers.invoice_attachment_bool import evaluate as evaluate_invoice_attachment

    decision = evaluate_invoice_attachment(
        InputContext(
            doc_type_code="invoice_attachment",
            text_original=str(features.get("invoices_text_original") or attachment.ocr_text or ""),
            text_german=text_for_parsing or None,
            attachment_filename=attachment.attachment_name,
        )
    )
    prefill: dict[str, Any] = {}
    for key in (*INVOICE_ATTACHMENT_PREFILL_FIELDS, "line_items", "notes"):
        value = decision.accepted_fields.get(key)
        if _has_prefill_value(value):
            prefill[key] = value
    db_session = db or object_session(item)
    if db_session is not None:
        prefill = _enrich_invoice_nr_from_siblings(
            db_session,
            item=item,
            attachment=attachment,
            prefill=prefill,
        )
    prefill.setdefault("currency", "EUR")
    fillable_fields = [
        key
        for key in (*INVOICE_ATTACHMENT_PREFILL_FIELDS, "line_items")
        if _has_prefill_value(prefill.get(key))
    ]
    return {
        "prefill": prefill,
        "field_meta": {},
        "fillable_fields": fillable_fields,
        "fillable_count": len(fillable_fields),
        "fillable_total": len(INVOICE_ATTACHMENT_PREFILL_FIELDS) + 1,
        "language_detected": features.get("language_detected"),
        "doc_type_confidence": features.get("doc_type_confidence"),
        "required_missing": list(decision.required_missing or []),
        "validation_flags": list(decision.validation_flags or []),
        "finalize_contract": {},
        "invoice_duplicate_preview": None,
    }


def build_attachment_invoice_preview(
    item: MailStageItem,
    attachment: MailStageAttachment,
    *,
    allow_llm_fallback: bool = True,
) -> dict[str, Any]:
    features = attachment.extracted_features or {}
    text_for_parsing = features.get("translation_text_de") or attachment.ocr_text or ""
    party_fields = _extract_invoice_party_fields(text_for_parsing, db=object_session(item))
    fallback_contact = _extract_contact_fields_from_text(text_for_parsing, fallback_email=item.sender_email)
    batch_forward = _is_batch_invoice_forward_item(item)
    invoice_nr = _normalize_invoice_number_candidate(features.get("invoice_no"))
    if not invoice_nr:
        invoice_nr = _extract_invoice_number_hint(text_for_parsing, db=object_session(item))
    sender_country = _infer_invoice_sender_country(
        text=text_for_parsing,
        sender_email=fallback_contact.get("sender_email") or item.sender_email,
        sender_company=party_fields.get("sender_company") or fallback_contact.get("sender_company"),
        sender_city=party_fields.get("sender_city") or fallback_contact.get("sender_city"),
    )
    auto_prefill: dict[str, Any] = {
        "invoice_nr": invoice_nr,
        "invoice_date": features.get("invoice_date_hint"),
        "value_net_euro": features.get("amount_net_hint"),
        "value_vat_euro": features.get("amount_vat_hint"),
        "value_gross_euro": features.get("amount_gross_hint") or features.get("amount_hint"),
        "tax_exchange": features.get("tax_exchange_hint"),
    }
    doc_type_code = _effective_doc_type_code(
        _attachment_classification_code(attachment, item)
        or features.get("classification_hint")
        or item.classification_type
        or "supplier_invoice"
    )
    if doc_type_code in INVOICE_CLASSIFICATIONS:
        try:
            matcher_decision = evaluate_for_doctype(
                InputContext(
                    doc_type_code=doc_type_code,
                    text_original=str(features.get("invoices_text_original") or attachment.ocr_text or ""),
                    text_german=text_for_parsing or None,
                    attachment_filename=attachment.attachment_name,
                    sender_email=item.sender_email,
                    prematch_entity_kind=item.entity_kind,
                    prematch_entity_id=str(item.prematch_entity_id) if item.prematch_entity_id else None,
                    extracted_features=features,
                )
            )
            for key in INVOICE_AUTO_EXTRACTION_FIELDS:
                extracted_value = matcher_decision.accepted_fields.get(key)
                if _has_prefill_value(extracted_value):
                    auto_prefill[key] = extracted_value
        except Exception:
            import logging

            logging.getLogger(__name__).exception(
                "invoice_preview_matcher_failed item=%s attachment=%s",
                item.id,
                attachment.id,
            )
    auto_prefill = _normalize_invoice_prefill_strings(auto_prefill)
    db_session = object_session(item)
    matched_mandant = None
    matched_customer = None
    mandant_match_meta: dict[str, Any] = {"score": 0, "reasons": []}
    customer_match_meta: dict[str, Any] = {"score": 0, "reasons": []}
    recipient_db: dict[str, Any] = {}
    sender_db_from_party: dict[str, Any] = {}
    party_validation_flags: list[str] = []
    proxy_mail_sender_edge_case = False
    sender_type_hint = "mandant" if str(item.entity_kind or "").strip() == "mandant" else "subunternehmer"
    invoice_type = _resolve_invoice_type(
        item=item,
        sender_type=sender_type_hint,
        attachment=attachment,
        party_fields=party_fields,
        doc_type_code=doc_type_code,
    )
    matched_contractor = None
    contractor_match_meta: dict[str, Any] = {"score": 0, "reasons": []}
    if db_session is not None and batch_forward and doc_type_code in INVOICE_CLASSIFICATIONS:
        from app.services.matchers.invoice_bool import (
            resolve_validated_contractor_sender,
            resolve_validated_mandant_recipient,
        )

        matched_contractor, sender_db_from_party, contractor_match_meta = resolve_validated_contractor_sender(
            db_session,
            invoice_text=text_for_parsing,
            ocr_party=party_fields,
            filename_hint=attachment.attachment_name,
        )
        matched_mandant, recipient_db, mandant_match_meta = resolve_validated_mandant_recipient(
            db_session,
            invoice_text=text_for_parsing,
            ocr_party=party_fields,
        )
    batch_sender_meta_keys: set[str] = set()
    batch_recipient_meta_keys: set[str] = set()
    if batch_forward and sender_db_from_party:
        for key, value in sender_db_from_party.items():
            if _has_prefill_value(value):
                batch_sender_meta_keys.add(key)
    if batch_forward and recipient_db:
        for key, value in recipient_db.items():
            if _has_prefill_value(value):
                batch_recipient_meta_keys.add(key)
    if db_session is not None and not batch_forward:
        from app.services.matchers.email_bool import resolve_matching_context
        from app.services.matchers.invoice_bool import resolve_invoice_parties

        matching_ctx = resolve_matching_context(item)
        party_result = resolve_invoice_parties(
            db_session,
            item=item,
            invoice_text=text_for_parsing,
            invoice_type=invoice_type,
            ocr_party=party_fields,
            matching_context=matching_ctx,
            filename_hint=attachment.attachment_name,
        )
        invoice_type = str(party_result.get("invoice_type") or invoice_type)
        matched_mandant = party_result.get("mandant") or party_result.get("matched_mandant")
        matched_customer = party_result.get("customer")
        mandant_match_meta = dict(party_result.get("mandant_match_meta") or mandant_match_meta)
        customer_match_meta = dict(party_result.get("customer_match_meta") or customer_match_meta)
        recipient_db = dict(party_result.get("recipient_fields") or {})
        sender_db_from_party = dict(party_result.get("sender_fields") or {})
        party_validation_flags = list(party_result.get("validation_flags") or [])
        proxy_mail_sender_edge_case = bool(party_result.get("proxy_mail_sender_edge_case"))
        # Fallback: if translation_text_de couldn't determine mandant (address values missing),
        # retry mandant matching with the raw original text (contains actual address data).
        if matched_mandant is None and db_session is not None:
            _original_text = str(features.get("invoices_text_original") or attachment.ocr_text or "").strip()
            if _original_text and _original_text != text_for_parsing.strip():
                from app.services.matchers.invoice_bool import (
                    find_best_mandant_by_invoice_text,
                    mandant_recipient_db_fields,
                )
                _fb_mandant, _fb_meta = find_best_mandant_by_invoice_text(
                    db_session, invoice_text=_original_text
                )
                if _fb_mandant is not None:
                    matched_mandant = _fb_mandant
                    mandant_match_meta = {**_fb_meta, "mandant_source_text": "original_text_fallback"}
                    if not any(v for v in recipient_db.values() if v):
                        recipient_db = mandant_recipient_db_fields(_fb_mandant)
    elif db_session is None:
        matched_mandant = None
        matched_customer = None
        mandant_match_meta = {"score": 0, "reasons": []}
        customer_match_meta = {"score": 0, "reasons": []}
        recipient_db = {}
        sender_db_from_party = {}
        party_validation_flags = []
        proxy_mail_sender_edge_case = False
    from app.services.matchers.invoice_bool import resolve_invoice_currency

    currency_decision = resolve_invoice_currency(
        entity_kind=item.entity_kind,
        sender_country=sender_country,
        mandant_country=(
            matched_mandant.country if matched_mandant is not None else None
        ),
        text=text_for_parsing,
    )
    invoice_currency = str(currency_decision.get("currency") or "EUR").upper()
    currency_low = invoice_currency.lower()
    amount_breakdown = _extract_invoice_amount_breakdown(
        text_for_parsing,
        preferred_currency=currency_low,
        db=db_session,
    )
    if amount_breakdown.get("gross"):
        auto_prefill["value_gross_euro"] = amount_breakdown.get("gross")
    if amount_breakdown.get("net"):
        auto_prefill["value_net_euro"] = amount_breakdown.get("net")
    if amount_breakdown.get("vat"):
        auto_prefill["value_vat_euro"] = amount_breakdown.get("vat")
    if amount_breakdown.get("vat_percent"):
        auto_prefill["value_vat_percent"] = amount_breakdown.get("vat_percent")
    if amount_breakdown.get("tax_exchange") is not None:
        auto_prefill["tax_exchange"] = bool(amount_breakdown.get("tax_exchange"))
    labeled_amounts = bool(
        amount_breakdown.get("gross")
        and amount_breakdown.get("net")
        and amount_breakdown.get("vat")
    )
    if not labeled_amounts:
        currency_total = _extract_total_for_currency(text_for_parsing, currency_low)
        if currency_total:
            auto_prefill["value_gross_euro"] = currency_total
    db_master: dict[str, Any] = {}
    db_history: dict[str, Any] = {}
    mandant_contact_id: str | None = None
    db_contact_default_keys: set[str] = set()
    if db_session is not None:
        try:
            from app.services.matchers.invoice_bool import (
                load_entity_master_prefill,
                mandant_recipient_db_fields,
                resolve_mandant_recipient_contact_prefill,
            )

            if batch_forward:
                if sender_db_from_party:
                    for key, value in sender_db_from_party.items():
                        if _has_prefill_value(value):
                            db_master[key] = value
                if matched_contractor is not None:
                    contractor_master = load_entity_master_prefill(
                        db_session,
                        entity_kind="subunternehmer",
                        entity_id=str(matched_contractor.id),
                    )
                    db_master.update(contractor_master)
            else:
                if proxy_mail_sender_edge_case:
                    db_master = {}
                    if sender_db_from_party:
                        for key, value in sender_db_from_party.items():
                            if _has_prefill_value(value):
                                db_master[key] = value
                else:
                    from app.services.matchers.invoice_bool import load_invoice_sender_master_for_stage_item

                    db_master = load_invoice_sender_master_for_stage_item(db_session, item)
            if invoice_type != "outgoing" and sender_db_from_party:
                for key, value in sender_db_from_party.items():
                    if _has_prefill_value(value):
                        db_master[key] = value
            if invoice_type == "outgoing":
                if sender_db_from_party:
                    for key, value in sender_db_from_party.items():
                        if _has_prefill_value(value):
                            db_master[key] = value
            elif matched_mandant is not None:
                db_master.update(mandant_recipient_db_fields(matched_mandant))
                early_contact = resolve_mandant_recipient_contact_prefill(
                    db_session,
                    mandant_id=matched_mandant.id,
                    recipient_company=matched_mandant.company_name,
                    invoice_text=text_for_parsing,
                )
                mandant_contact_id = early_contact.pop("mandant_contact_id", None)
                for key, value in early_contact.items():
                    if _has_prefill_value(value):
                        db_master[key] = value
                        db_contact_default_keys.add(key)
            if not str(db_master.get("sender_country") or "").strip():
                db_master["sender_country"] = sender_country
        except Exception:
            import logging

            logging.getLogger(__name__).exception(
                "invoice_preview_db_enrich_failed item=%s attachment=%s",
                item.id,
                attachment.id,
            )
            db_master = {}
            db_history = {}
    llm_pass = features.get("llm_second_pass")
    if not isinstance(llm_pass, dict) and allow_llm_fallback and _invoice_auto_fields_need_llm(features):
        llm_pass = _llm_invoice_second_pass(
            text_for_parsing,
            attachment.attachment_name,
            currency=invoice_currency,
        )
    elif not isinstance(llm_pass, dict):
        llm_pass = {"fields": {}, "confidence": {}, "missing_required": [], "validation_flags": []}
    typed_extract = features.get("typed_extraction") if isinstance(features.get("typed_extraction"), dict) else {}
    typed_fields = typed_extract.get("fields") if isinstance(typed_extract, dict) else {}
    typed_confidence = typed_extract.get("confidence") if isinstance(typed_extract, dict) else {}
    llm_fields = llm_pass.get("fields") if isinstance(llm_pass, dict) else {}
    llm_confidence = llm_pass.get("confidence") if isinstance(llm_pass, dict) else {}
    field_meta: dict[str, dict[str, Any]] = {}
    merged_prefill: dict[str, Any] = {}

    def _party_field_source(field_key: str) -> str:
        if field_key in db_contact_default_keys:
            return "db_mandant_contact_default"
        if field_key in batch_sender_meta_keys:
            return "db_contractor"
        if field_key in batch_recipient_meta_keys or (
            field_key.startswith("recipient_") and matched_mandant is not None
        ):
            return "db_mandant_validated"
        return "db_entity"

    for key in INVOICE_PREFILL_FIELDS:
        if key in INVOICE_AUTO_EXTRACTION_FIELDS:
            deterministic_value = auto_prefill.get(key)
            llm_value = (
                (typed_fields or {}).get(key)
                if isinstance(typed_fields, dict) and _has_prefill_value((typed_fields or {}).get(key))
                else ((llm_fields or {}).get(key) if isinstance(llm_fields, dict) else None)
            )
            value = deterministic_value if _has_prefill_value(deterministic_value) else llm_value
            source = "auto" if _has_prefill_value(deterministic_value) else ("llm" if _has_prefill_value(llm_value) else "none")
            confidence = 0.82 if source == "auto" else float(
                (typed_confidence or {}).get(key) or (llm_confidence or {}).get(key) or 0.0
            )
            merged_prefill[key] = value
            field_meta[key] = {
                "source": source,
                "confidence": round(confidence, 3),
                "validation_state": _field_validation_state(key, value, source, confidence),
            }
            continue
        if key in {"recipient_name", "recipient_firstname"} and _has_prefill_value(db_master.get(key)):
            db_last = str(db_master.get("recipient_name") or "").strip()
            db_first = str(db_master.get("recipient_firstname") or "").strip()
            if not _recipient_person_in_invoice_text(text_for_parsing, last_name=db_last, first_name=db_first):
                merged_prefill[key] = None
                field_meta[key] = {"source": "none", "confidence": 0.0, "validation_state": "empty"}
                continue
        if _has_prefill_value(db_master.get(key)):
            merged_prefill[key] = db_master.get(key)
            field_meta[key] = {
                "source": _party_field_source(key),
                "confidence": 1.0,
                "validation_state": "filled",
            }
            continue
        merged_prefill[key] = None
        field_meta[key] = {"source": "none", "confidence": 0.0, "validation_state": "empty"}
    tax_id_value = auto_prefill.get("tax_id")
    if not _has_prefill_value(tax_id_value) and isinstance(typed_fields, dict):
        tax_id_value = typed_fields.get("tax_id")
    if not _has_prefill_value(tax_id_value) and isinstance(llm_fields, dict):
        tax_id_value = llm_fields.get("tax_id")
    if str(tax_id_value or "").strip():
        merged_prefill["tax_id"] = tax_id_value
        field_meta["tax_id"] = {
            "source": "auto" if _has_prefill_value(auto_prefill.get("tax_id")) else "llm",
            "confidence": round(float((typed_confidence or {}).get("tax_id") or (llm_confidence or {}).get("tax_id") or 0.0), 3),
            "validation_state": _field_validation_state(
                "tax_id",
                tax_id_value,
                "auto" if _has_prefill_value(auto_prefill.get("tax_id")) else "llm",
                0.8,
            ),
        }
    prefill = _normalize_invoice_prefill_strings(merged_prefill)
    prefill["currency"] = invoice_currency
    # recipient_name must be person last-name only; split full names into lastname/firstname.
    rec_name = str(prefill.get("recipient_name") or "").strip()
    rec_first = str(prefill.get("recipient_firstname") or "").strip()
    if rec_name:
        last, first = _split_person_name(rec_name)
        if first and not rec_first:
            prefill["recipient_firstname"] = first
            prefill["recipient_name"] = last
    currency_total_after_merge = _extract_total_for_currency(text_for_parsing, currency_low)
    if currency_total_after_merge and not _has_prefill_value(prefill.get("value_gross_euro")):
        prefill["value_gross_euro"] = currency_total_after_merge
    vat_dec = _parse_euro_decimal(prefill.get("value_vat_euro"))
    if prefill.get("tax_exchange") is None and not labeled_amounts:
        prefill["tax_exchange"] = vat_dec is None or vat_dec == Decimal("0")
    if not _has_prefill_value(prefill.get("value_vat_percent")):
        vat_percent_hint = features.get("amount_vat_percent_hint")
        if vat_percent_hint is not None and str(vat_percent_hint).strip() != "":
            prefill["value_vat_percent"] = str(vat_percent_hint)
    if _has_reverse_charge_hint(text_for_parsing) and not labeled_amounts:
        prefill["tax_exchange"] = True
        total_for_tax_exchange = prefill.get("value_gross_euro") or prefill.get("value_net_euro")
        if _has_prefill_value(total_for_tax_exchange):
            prefill["value_net_euro"] = total_for_tax_exchange
            prefill["value_gross_euro"] = total_for_tax_exchange
        prefill["value_vat_euro"] = "0.00"
        prefill["value_vat_percent"] = "0.00"
        for company_field in ("recipient_company", "sender_company"):
            sanitized = _sanitize_company_candidate(prefill.get(company_field))
            prefill[company_field] = sanitized
        if not _sanitize_company_candidate(prefill.get("recipient_name")):
            prefill["recipient_name"] = None

    prefill.update(
        reconcile_invoice_amount_fields(
            prefill,
            currency=invoice_currency,
            text=text_for_parsing,
            trust_labeled=labeled_amounts,
        )
    )
    required_missing = list(typed_extract.get("missing_required") or llm_pass.get("missing_required") or [])
    validation_flags = list(typed_extract.get("validation_flags") or llm_pass.get("validation_flags") or [])
    validation_flags.extend(prefill.pop("validation_flags", []) or [])
    validation_flags.extend(party_validation_flags)
    vat_dec_final = _parse_euro_decimal(prefill.get("value_vat_euro"))
    total_dec_final = _parse_euro_decimal(prefill.get("value_gross_euro"))
    if vat_dec_final is not None and total_dec_final is not None and vat_dec_final == total_dec_final:
        if bool(prefill.get("tax_exchange")):
            prefill["value_vat_euro"] = "0.00"
            prefill["value_vat_percent"] = "0.00"
        else:
            prefill["value_vat_euro"] = None
            validation_flags.append("vat_equals_total_implausible")
    recipient_company_text = str(prefill.get("recipient_company") or "").strip()
    recipient_name_text = str(prefill.get("recipient_name") or "").strip()
    if recipient_company_text and _sanitize_company_candidate(recipient_company_text) is None:
        validation_flags.append("recipient_company_implausible")
        prefill["recipient_company"] = None
    if recipient_name_text and not _looks_person_name_line(recipient_name_text):
        if _sanitize_company_candidate(recipient_name_text) is None:
            validation_flags.append("recipient_name_implausible")
            prefill["recipient_name"] = None
    if db_session is not None and invoice_type != "outgoing":
        from app.services.matchers.invoice_bool import resolve_mandant_recipient_contact_prefill

        contact_prefill = resolve_mandant_recipient_contact_prefill(
            db_session,
            mandant_id=matched_mandant.id if matched_mandant is not None else None,
            recipient_company=prefill.get("recipient_company"),
            invoice_text=text_for_parsing,
        )
        contact_prefill_id = contact_prefill.pop("mandant_contact_id", None)
        if contact_prefill_id and not mandant_contact_id:
            mandant_contact_id = contact_prefill_id
        for key in ("recipient_name", "recipient_firstname"):
            db_val = contact_prefill.get(key)
            if not _has_prefill_value(db_val):
                continue
            meta = field_meta.get(key) or {}
            src = str(meta.get("source") or "none")
            if not _has_prefill_value(prefill.get(key)) or src in {"llm", "none", "auto"}:
                prefill[key] = db_val
                db_master[key] = db_val
                db_contact_default_keys.add(key)
                field_meta[key] = {
                    "source": "db_mandant_contact_default",
                    "confidence": 1.0,
                    "validation_state": "filled",
                }
    # Final deterministic contract: LLM is proposal only, policy decides.
    auto_deterministic = {
        key: prefill.get(key)
        for key in INVOICE_AUTO_EXTRACTION_FIELDS
        if _has_prefill_value(prefill.get(key))
    }
    policy_contract = evaluate_policy(
        context=InvoiceInputContext(
            attachment_id=str(attachment.id),
            stage_item_id=str(item.id),
            sender_email=item.sender_email,
            text_original=features.get("invoices_text_original") or attachment.ocr_text,
            text_german=features.get("invoice_text_german") or features.get("translation_text_de"),
            language_detected=features.get("language_detected"),
        ),
        proposals=InvoiceProposalSet(
            db_master=dict(db_master),
            db_history={},
            deterministic=auto_deterministic,
            learned=dict(features.get("learning_proposal") or {}),
            llm={
                key: value
                for key, value in (llm_fields or {}).items()
                if key in INVOICE_AUTO_EXTRACTION_FIELDS
            },
            typed_llm={
                key: value
                for key, value in (typed_fields or {}).items()
                if key in INVOICE_AUTO_EXTRACTION_FIELDS
            },
        ),
    )
    prefill = _normalize_invoice_prefill_strings(dict(policy_contract.final_fields or {}))
    prefill = _prefer_mandant_recipient_fields(item, prefill)
    prefill["currency"] = invoice_currency
    prefill.update(
        reconcile_invoice_amount_fields(
            prefill,
            currency=invoice_currency,
            text=text_for_parsing,
        )
    )
    if matched_mandant is not None:
        from app.services.matchers.invoice_bool import (
            mandant_recipient_db_fields,
            resolve_mandant_recipient_contact_prefill,
        )

        mandant_recipient = mandant_recipient_db_fields(matched_mandant)
        prefill.update(mandant_recipient)
        if db_session is not None:
            contact_prefill = resolve_mandant_recipient_contact_prefill(
                db_session,
                mandant_id=matched_mandant.id,
                recipient_company=matched_mandant.company_name,
                invoice_text=text_for_parsing,
            )
            contact_prefill_id = contact_prefill.pop("mandant_contact_id", None)
            if contact_prefill_id and not mandant_contact_id:
                mandant_contact_id = contact_prefill_id
            for key, value in contact_prefill.items():
                if _has_prefill_value(value):
                    prefill[key] = value
                    field_meta[key] = {
                        "source": "db_mandant_contact_default",
                        "confidence": 1.0,
                        "validation_state": "filled",
                    }
        for key in mandant_recipient:
            if key not in {"recipient_name", "recipient_firstname"}:
                field_meta[key] = {
                    "source": "db_mandant_validated",
                    "confidence": 1.0,
                    "validation_state": "filled",
                }
    for key, value in db_master.items():
        if _has_prefill_value(value):
            if key in db_contact_default_keys:
                source = "db_mandant_contact_default"
            else:
                source = "db_mandant" if key.startswith("recipient_") and matched_mandant is not None else "db_entity"
            field_meta[key] = {
                "source": source,
                "confidence": 1.0,
                "validation_state": "filled",
            }
    for field in policy_contract.rejected_fields.keys():
        if field in field_meta:
            field_meta[field]["validation_state"] = "rejected"
            field_meta[field]["source"] = "policy_reject"
    required_missing = sorted(set(required_missing + list(policy_contract.required_missing or [])))
    validation_flags = sorted(set(validation_flags + list(policy_contract.validation_flags or [])))
    prefill = _strip_recipient_person_unless_in_invoice_text(prefill, text_for_parsing)
    if matched_contractor is not None:
        prefill["contractor_id"] = str(matched_contractor.id)
    fillable_fields = [key for key in INVOICE_PREFILL_FIELDS if _has_prefill_value(prefill.get(key))]
    from app.services.matchers.commit_invoice import _commit_gate

    commit_eligible, edge_case_report = _commit_gate(
        {
            "finalize_contract": policy_contract.model_dump(),
            "required_missing": required_missing,
            "validation_flags": validation_flags,
            "mandant_match": (
                {
                    "mandant_id": str(matched_mandant.id),
                }
                if matched_mandant is not None
                else None
            ),
            "invoice_type": invoice_type,
            "batch_invoice_forward": batch_forward,
            "prefill": prefill,
        },
        force=_has_manual_override(item),
    )
    duplicate_preview: dict[str, Any] | None = None
    if db_session is not None:
        from app.services import invoice_commit_resolution

        try:
            duplicate_preview = invoice_commit_resolution.build_duplicate_preview_context(
                db_session,
                item=item,
                attachment=attachment,
                suggestion=dict(prefill),
            )
        except Exception:
            import logging

            logging.getLogger(__name__).exception(
                "invoice_duplicate_preview_failed item=%s attachment=%s",
                item.id,
                attachment.id,
            )
    return {
        "prefill": prefill,
        "field_meta": field_meta,
        "fillable_fields": fillable_fields,
        "fillable_count": len(fillable_fields),
        "fillable_total": len(INVOICE_PREFILL_FIELDS),
        "language_detected": features.get("language_detected"),
        "doc_type_confidence": features.get("doc_type_confidence"),
        "required_missing": required_missing,
        "validation_flags": validation_flags,
        "finalize_contract": policy_contract.model_dump(),
        "commit_eligible": commit_eligible,
        "edge_case_report": edge_case_report,
        "invoice_duplicate_preview": duplicate_preview,
        "mandant_match": (
            {
                "mandant_id": str(matched_mandant.id),
                "company_name": matched_mandant.company_name,
                "score": int(mandant_match_meta.get("score") or 0),
                "reasons": list(mandant_match_meta.get("reasons") or []),
            }
            if matched_mandant is not None
            else None
        ),
        "mandant_contact_id": mandant_contact_id,
        "currency": invoice_currency,
        "currency_reason": currency_decision.get("reason"),
        "invoice_type": invoice_type,
        "batch_invoice_forward": batch_forward,
        "proxy_mail_sender_edge_case": proxy_mail_sender_edge_case,
        "contractor_match": (
            {
                "contractor_id": str(matched_contractor.id),
                "contractor_name": matched_contractor.contractor_name,
                "score": int(contractor_match_meta.get("score") or 0),
                "reasons": list(contractor_match_meta.get("reasons") or []),
            }
            if matched_contractor is not None
            else None
        ),
    }


def _extract_signature(text: str | None) -> str | None:
    if not text:
        return None
    raw = str(text).strip()
    if not raw:
        return None
    markers = ["mit freundlichen", "best regards", "--", "pozdrawiam", "danke"]
    low = raw.lower()
    for marker in markers:
        idx = low.rfind(marker)
        if idx >= 0:
            sig = raw[idx:]
            return sig[:1200]
    if len(raw) > 300:
        return raw[-300:]
    return raw


def _sync_stage_item_body_from_graph(
    client: GraphMailClient,
    *,
    mailbox: str,
    message_id: str,
    item: MailStageItem,
    graph_preview: str | None,
) -> bool:
    try:
        body_pack = client.fetch_message_body(mailbox, message_id)
    except GraphMailError:
        return False
    except Exception:  # noqa: BLE001
        return False
    apply_graph_message_body_to_stage_item(
        item,
        body_pack,
        graph_preview=graph_preview,
        extract_signature=_extract_signature,
    )
    return True


def _ensure_document_type_seed_row(
    db: Session,
    *,
    code: str,
    label_de: str,
    has_expiry: bool,
    is_mandatory_default: bool = False,
) -> bool:
    existing = db.execute(
        select(DocumentType.id)
        .where(DocumentType.code == code)
        .order_by(DocumentType.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if existing:
        return False
    db.add(
        DocumentType(
            code=code,
            label_de=label_de,
            file_format="PDF",
            has_expiry=has_expiry,
            is_mandatory_default=is_mandatory_default,
        )
    )
    db.flush()
    return True


def _ensure_runtime_document_types(db: Session) -> None:
    created = _ensure_document_type_seed_row(
        db,
        code="tax_certificate",
        label_de="Steuerbescheinigung",
        has_expiry=True,
        is_mandatory_default=False,
    )
    if created:
        logger.info("runtime-document-types: inserted missing core rows")


def ensure_mail_stage_attachments_schema(db: Session) -> None:
    global _MAIL_STAGE_ATTACHMENTS_SCHEMA_READY
    if _MAIL_STAGE_ATTACHMENTS_SCHEMA_READY:
        return
    with _MAIL_STAGE_SCHEMA_LOCK:
        if _MAIL_STAGE_ATTACHMENTS_SCHEMA_READY:
            return
        existing_cols = set(
            str(name)
            for name in db.execute(
                text(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = 'mail_stage_attachments'
                      AND column_name IN ('exclude_from_commit', 'exclude_reason_code')
                    """
                )
            ).scalars().all()
        )
        if "exclude_from_commit" not in existing_cols:
            db.execute(
                text(
                    "ALTER TABLE mail_stage_attachments "
                    "ADD COLUMN IF NOT EXISTS exclude_from_commit BOOLEAN NOT NULL DEFAULT FALSE"
                )
            )
            db.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_mail_stage_attachments_exclude_from_commit "
                    "ON mail_stage_attachments (exclude_from_commit)"
                )
            )
        if "exclude_reason_code" not in existing_cols:
            db.execute(
                text(
                    "ALTER TABLE mail_stage_attachments "
                    "ADD COLUMN IF NOT EXISTS exclude_reason_code VARCHAR(64)"
                )
            )
        _MAIL_STAGE_ATTACHMENTS_SCHEMA_READY = True


def _sanitize_attachment_filename(value: str | None, fallback: str = "attachment.bin") -> str:
    """Filesystem-safe attachment name: strip %, collapse dots in stem, normalize specials."""
    raw = Path(str(value or "").strip()).name
    if not raw:
        return fallback
    raw = raw.replace("%", "")
    stem = Path(raw).stem.replace(".", "_").replace("%", "")
    ext = Path(raw).suffix.lower().replace("%", "")
    stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", stem)
    stem = re.sub(r"_+", "_", stem).strip("_")
    ext = re.sub(r"[^a-z0-9.]+", "", ext)
    if ext and not ext.startswith("."):
        ext = f".{ext.lstrip('.')}"
    safe = f"{stem}{ext}" if stem else fallback
    return safe[:220] or fallback


def _store_bytes(mailbox: str, message_id: str, file_name: str, data: bytes) -> str:
    root = resolve_storage_directory(None, ort="raw_email", create=True)
    sub = root / _normalize(mailbox) / _normalize(message_id)
    sub.mkdir(parents=True, exist_ok=True)
    safe_name = _sanitize_attachment_filename(file_name, "attachment.bin")
    target = sub / safe_name
    target.write_bytes(data)
    return str(target)


def _safe_storage_name(value: str | None, fallback: str) -> str:
    return _sanitize_attachment_filename(value, fallback)


def _safe_invoice_token(value: str | None, fallback: str) -> str:
    raw = str(value or "").strip().lower()
    # Keep invoice storage names deterministic and filesystem-safe.
    safe = re.sub(r"[^a-z0-9]+", "_", raw).strip("_")
    safe = re.sub(r"_+", "_", safe)
    return safe or fallback


def _file_extension_from_name(name: str | None, fallback: str = ".pdf") -> str:
    ext = Path(str(name or "")).suffix.lower()
    if not ext or len(ext) > 8:
        return fallback
    return ext


def _invoice_standard_filename(
    *,
    item: MailStageItem,
    attachment: MailStageAttachment,
    suggestion: dict[str, Any] | None,
) -> str:
    suggested_date = _coerce_date((suggestion or {}).get("invoice_date")) if suggestion else None
    date_part = (suggested_date or datetime.now(UTC).date()).strftime("%Y%m%d")
    entity_kind = (item.entity_kind or "").strip().lower()
    doc_type_code = CLASSIFICATION_TO_DOC_TYPE.get(item.classification_type) or "document_type"
    doc_type_part = _safe_invoice_token(doc_type_code, "document_type")
    if entity_kind == "lieferant":
        supplier_name = (
            (suggestion or {}).get("sender_company")
            or (suggestion or {}).get("sender_name")
            or item.prematch_label
            or item.sender_name
            or "unbekannt"
        )
        supplier_part = _safe_invoice_token(supplier_name, "unbekannt")
        return f"{date_part}_{supplier_part}_{doc_type_part}.pdf"

    subcontractor_last = (
        (suggestion or {}).get("sender_name")
        or (suggestion or {}).get("sender_company")
        or item.prematch_label
        or item.sender_name
        or "unbekannt"
    )
    subcontractor_first = (suggestion or {}).get("sender_firstname") or ""
    if not subcontractor_first and item.prematch_label:
        parts = str(item.prematch_label).strip().split()
        if len(parts) > 1:
            subcontractor_first = " ".join(parts[1:])
    last_part = _safe_invoice_token(subcontractor_last, "unbekannt")
    first_part = _safe_invoice_token(subcontractor_first, "na")
    return f"{date_part}_{last_part}_{first_part}_{doc_type_part}.pdf"


def _committed_scheine_attachment_path(
    item: MailStageItem,
    attachment: MailStageAttachment,
    *,
    doc_type_code: str,
) -> Path:
    db = object_session(item)
    owner_kind = _normalize(item.entity_kind or "unknown") or "unknown"
    owner_ref = _normalize(item.prematch_entity_id or item.prematch_label or "unassigned") or "unassigned"
    doc_type = _normalize(doc_type_code or "other") or "other"
    year = str(datetime.now(UTC).year)
    target_dir = resolve_storage_directory(
        db,
        ort="committed_documents",
        create=True,
        owner_kind=owner_kind,
        owner_ref=owner_ref,
        doc_type=doc_type,
        year=year,
    )
    stem = _safe_storage_name(attachment.attachment_name, "attachment.bin")
    file_name = f"{attachment.file_hash[:12]}_{stem}"
    return target_dir / file_name


def _copy_stage_attachment_for_commit(
    item: MailStageItem,
    att: MailStageAttachment,
    *,
    doc_type_code: str,
) -> Path | None:
    prepared = _prepare_commit_file(att)
    if prepared.get("convert_error"):
        return None
    source_path = Path(prepared["primary_path"])
    if not source_path.exists():
        return None
    target_path = _committed_scheine_attachment_path(item, att, doc_type_code=doc_type_code)
    if not target_path.exists():
        shutil.copy2(source_path, target_path)
    return target_path


def _committed_mail_attachment_path(item: MailStageItem, attachment: MailStageAttachment) -> Path:
    db = object_session(item)
    owner_kind = _normalize(item.entity_kind or "unknown") or "unknown"
    owner_ref = _normalize(item.prematch_entity_id or item.prematch_label or "unassigned") or "unassigned"
    doc_type = _normalize(_effective_doc_type_code(item.classification_type) or "other") or "other"
    year = str(datetime.now(UTC).year)
    target_dir = resolve_storage_directory(
        db,
        ort="committed_documents",
        create=True,
        owner_kind=owner_kind,
        owner_ref=owner_ref,
        doc_type=doc_type,
        year=year,
    )
    stem = _safe_storage_name(attachment.attachment_name, "attachment.bin")
    file_name = f"{attachment.file_hash[:12]}_{stem}"
    return target_dir / file_name


def _incoming_invoice_document_path(
    item: MailStageItem,
    attachment: MailStageAttachment,
    *,
    suggestion: dict[str, Any] | None = None,
) -> Path:
    invoice_bucket = (
        "lieferant"
        if (item.entity_kind or "").strip().lower() == "lieferant"
        else "subunternehmer"
    )
    root = resolve_storage_directory(
        object_session(item),
        ort=f"rechnungseingang_{invoice_bucket}",
        create=True,
    )
    base_name = _invoice_standard_filename(item=item, attachment=attachment, suggestion=suggestion)
    target = root / base_name
    if not target.exists():
        return target
    stem = target.stem
    suffix = target.suffix
    idx = 1
    while True:
        candidate = root / f"{stem}_{idx:02d}{suffix}"
        if not candidate.exists():
            return candidate
        idx += 1


def _wrong_invoice_document_path(
    attachment: MailStageAttachment,
    *,
    suggestion: dict[str, Any] | None = None,
    item: MailStageItem | None = None,
) -> Path:
    root = resolve_storage_directory(
        object_session(item) if item is not None else None,
        ort="rechnungseingang_wrong",
        create=True,
    )
    if item is not None:
        base_name = _invoice_standard_filename(item=item, attachment=attachment, suggestion=suggestion)
    else:
        base_name = attachment.attachment_name or f"{attachment.file_hash[:12]}.pdf"
    target = root / base_name
    if not target.exists():
        return target
    stem = target.stem
    suffix = target.suffix
    idx = 1
    while True:
        candidate = root / f"{stem}_{idx:02d}{suffix}"
        if not candidate.exists():
            return candidate
        idx += 1


def _prepare_commit_file(att: MailStageAttachment) -> dict[str, Any]:
    source_path = Path(att.storage_path)
    prepared: dict[str, Any] = {
        "source_path": source_path,
        "primary_path": source_path,
        "primary_mime": att.mime_type or "application/octet-stream",
        "source_file_path": None,
        "source_original_filename": None,
        "source_mime_type": None,
        "convert_error": None,
    }
    if not source_path.exists():
        prepared["convert_error"] = "source_missing"
        return prepared
    if is_office_document(mime_type=att.mime_type, filename=att.attachment_name):
        features = dict(att.extracted_features or {})
        preview_raw = features.get("preview_pdf_path")
        preview_path = Path(str(preview_raw)) if preview_raw else preview_pdf_path_for_source(source_path)
        if preview_path.exists() and preview_path.stat().st_size > 0:
            prepared["primary_path"] = preview_path
            prepared["primary_mime"] = "application/pdf"
            prepared["source_file_path"] = str(features.get("source_file_path") or source_path)
            prepared["source_original_filename"] = features.get("source_original_filename") or att.attachment_name
            prepared["source_mime_type"] = features.get("source_mime_type") or att.mime_type or "application/octet-stream"
            return prepared
        convert_result = convert_and_save_doc(
            source_path,
            original_filename=att.attachment_name,
            source_mime_type=att.mime_type,
        )
        if convert_result.get("convert_status") == "done" and convert_result.get("preview_pdf_path"):
            prepared["primary_path"] = Path(str(convert_result["preview_pdf_path"]))
            prepared["primary_mime"] = "application/pdf"
            prepared["source_file_path"] = convert_result.get("source_file_path")
            prepared["source_original_filename"] = convert_result.get("source_original_filename")
            prepared["source_mime_type"] = convert_result.get("source_mime_type")
        else:
            prepared["convert_error"] = convert_result.get("convert_error") or "office_convert_failed"
    return prepared


def _office_feature_patch_from_convert(convert_result: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_file_path": convert_result.get("source_file_path"),
        "source_original_filename": convert_result.get("source_original_filename"),
        "source_mime_type": convert_result.get("source_mime_type"),
        "preview_pdf_path": convert_result.get("preview_pdf_path"),
        "office_convert_status": convert_result.get("convert_status"),
        "office_convert_error": convert_result.get("convert_error"),
    }


def _prepare_office_working_file(
    *,
    source_path: Path,
    attachment_name: str | None,
    mime_type: str | None,
    existing_features: dict[str, Any] | None = None,
) -> tuple[Path, dict[str, Any], list[str]]:
    """Resolve a PDF working file for Office attachments before text extraction."""
    flags: list[str] = []
    if not is_office_document(mime_type=mime_type, filename=attachment_name):
        return source_path, {}, flags

    existing = dict(existing_features or {})
    preview_raw = existing.get("preview_pdf_path")
    preview_path = Path(str(preview_raw)) if preview_raw else preview_pdf_path_for_source(source_path)
    if preview_path.exists() and preview_path.stat().st_size > 0:
        flags.append("office_converted_for_preview")
        return preview_path, {
            "source_file_path": existing.get("source_file_path") or str(source_path),
            "source_original_filename": existing.get("source_original_filename") or attachment_name,
            "source_mime_type": existing.get("source_mime_type") or mime_type,
            "preview_pdf_path": str(preview_path),
            "office_convert_status": "done",
            "office_convert_error": None,
        }, flags

    convert_result = convert_and_save_doc(
        source_path,
        original_filename=attachment_name,
        source_mime_type=mime_type,
    )
    feature_patch = _office_feature_patch_from_convert(convert_result)
    if convert_result.get("convert_status") == "done" and convert_result.get("preview_pdf_path"):
        flags.append("office_converted_for_preview")
        return Path(str(convert_result["preview_pdf_path"])), feature_patch, flags
    if convert_result.get("convert_status") == "failed":
        err = str(convert_result.get("convert_error") or "office_convert_failed")[:80]
        flags.append(f"office_convert_failed:{err}")
    return source_path, feature_patch, flags


def _image_feature_patch_from_convert(convert_result: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_file_path": convert_result.get("source_file_path"),
        "source_original_filename": convert_result.get("source_original_filename"),
        "source_mime_type": convert_result.get("source_mime_type"),
        "preview_pdf_path": convert_result.get("preview_pdf_path"),
        "image_convert_status": convert_result.get("convert_status"),
        "image_convert_error": convert_result.get("convert_error"),
    }


def _prepare_image_working_file(
    *,
    source_path: Path,
    attachment_name: str | None,
    mime_type: str | None,
    existing_features: dict[str, Any] | None = None,
) -> tuple[Path, dict[str, Any], list[str]]:
    """Resolve a PDF working file for raster images before text extraction / vision OCR."""
    flags: list[str] = []
    if not is_raster_image_document(mime_type=mime_type, filename=attachment_name):
        return source_path, {}, flags

    existing = dict(existing_features or {})
    preview_raw = existing.get("preview_pdf_path")
    preview_path = Path(str(preview_raw)) if preview_raw else preview_pdf_path_for_source(source_path)
    if preview_path.exists() and preview_path.stat().st_size > 0:
        flags.append("image_converted_for_preview")
        return preview_path, {
            "source_file_path": existing.get("source_file_path") or str(source_path),
            "source_original_filename": existing.get("source_original_filename") or attachment_name,
            "source_mime_type": existing.get("source_mime_type") or mime_type,
            "preview_pdf_path": str(preview_path),
            "image_convert_status": "done",
            "image_convert_error": None,
        }, flags

    convert_result = convert_and_save_image(
        source_path,
        original_filename=attachment_name,
        source_mime_type=mime_type,
    )
    feature_patch = _image_feature_patch_from_convert(convert_result)
    if convert_result.get("convert_status") == "done" and convert_result.get("preview_pdf_path"):
        flags.append("image_converted_for_preview")
        return Path(str(convert_result["preview_pdf_path"])), feature_patch, flags
    if convert_result.get("convert_status") == "failed":
        err = str(convert_result.get("convert_error") or "image_convert_failed")[:80]
        flags.append(f"image_convert_failed:{err}")
    return source_path, feature_patch, flags


def _typed_storage_commit_path(
    *,
    item: MailStageItem,
    attachment: MailStageAttachment,
    category: str,
    bucket: str,
    preferred_name: str | None = None,
    db: Session | None = None,
) -> Path:
    session = db or object_session(item)
    ort = ort_for_category_bucket(category, bucket)
    root = resolve_storage_directory(session, ort=ort, create=True, bucket=bucket)
    base_name = preferred_name or attachment.attachment_name or "document.pdf"
    if not Path(base_name).suffix:
        base_name = f"{Path(base_name).stem}.pdf"
    target = root / Path(base_name).name
    if not target.exists():
        return target
    stem = target.stem
    suffix = target.suffix
    idx = 1
    while True:
        candidate = root / f"{stem}_{idx:02d}{suffix}"
        if not candidate.exists():
            return candidate
        idx += 1


def _resolve_commit_sender_context(item: MailStageItem) -> tuple[str, str | None]:
    sender_type = (
        "lieferant"
        if item.entity_kind == "lieferant"
        else ("mandant" if item.entity_kind == "mandant" else ("kunde" if item.entity_kind == "kunde" else "subunternehmer"))
    )
    sender_reference_id = (
        item.prematch_entity_id
        if item.prematch_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", item.prematch_entity_id)
        else None
    )
    return sender_type, sender_reference_id


def _resolve_attachment_commit_sender_context(
    db: Session,
    *,
    item: MailStageItem,
    attachment: MailStageAttachment,
    suggestion: dict[str, Any] | None = None,
) -> tuple[str, str | None]:
    """Per-attachment sender for invoice commit; batch forwards use PDF contractor match, not mail prematch."""
    sender_type, sender_reference_id = _resolve_commit_sender_context(item)
    if not _is_batch_invoice_forward_item(item):
        if sender_type == "subunternehmer" and sender_reference_id:
            from app.services.matchers.invoice_bool import resolve_subcontractor_contractor_id

            contractor_id = resolve_subcontractor_contractor_id(
                db, entity_kind=item.entity_kind, entity_id=sender_reference_id
            )
            if contractor_id is not None:
                sender_reference_id = str(contractor_id)
        return sender_type, sender_reference_id

    preview = build_attachment_invoice_preview(item, attachment)
    contractor_match = dict(preview.get("contractor_match") or {})
    prefill = dict(preview.get("prefill") or {})
    contractor_id = (
        contractor_match.get("contractor_id")
        or prefill.get("contractor_id")
        or (suggestion or {}).get("contractor_id")
    )
    if contractor_id and re.fullmatch(r"[0-9a-fA-F-]{36}", str(contractor_id)):
        return "subunternehmer", str(contractor_id)
    return "subunternehmer", None


def _attachment_matcher_accepted_fields(
    *,
    item: MailStageItem,
    att: MailStageAttachment,
    doc_type_code: str,
    db: Session | None = None,
) -> dict[str, Any]:
    features = dict(att.extracted_features or {})
    text_original = str(features.get("invoices_text_original") or att.ocr_text or "")
    text_german = str(
        features.get("invoice_text_german")
        or features.get("translation_text_de")
        or text_original
    )
    decision = evaluate_for_doctype(
        InputContext(
            doc_type_code=doc_type_code,
            text_original=text_original,
            text_german=text_german,
            attachment_filename=att.attachment_name,
            sender_email=item.sender_email,
            prematch_entity_kind=item.entity_kind,
            prematch_entity_id=str(item.prematch_entity_id) if item.prematch_entity_id else None,
            extracted_features=features,
        ),
        db=db,
    )
    return dict(decision.accepted_fields or {})


def _invoice_notes_dict(row: DocumentInvoice) -> dict[str, Any]:
    raw = str(row.notes or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {"legacy_notes": raw}
    except json.JSONDecodeError:
        return {"legacy_notes": raw}


def _invoice_notes_write(row: DocumentInvoice, patch: dict[str, Any]) -> None:
    meta = _invoice_notes_dict(row)
    for key, value in patch.items():
        if value is None:
            meta.pop(key, None)
        else:
            meta[key] = value
    row.notes = json.dumps(meta, ensure_ascii=False)


def _invoice_sharepoint_status(row: DocumentInvoice) -> str:
    return str(_invoice_notes_dict(row).get("sharepoint_copy_status") or "pending")


def _invoice_sharepoint_retry_due(row: DocumentInvoice, *, now: datetime) -> bool:
    meta = _invoice_notes_dict(row)
    next_retry_raw = meta.get("sharepoint_copy_next_retry_at")
    if not next_retry_raw:
        return True
    try:
        next_retry = datetime.fromisoformat(str(next_retry_raw).replace("Z", "+00:00"))
    except ValueError:
        return True
    if next_retry.tzinfo is None:
        next_retry = next_retry.replace(tzinfo=UTC)
    return next_retry <= now


def _mark_invoice_sharepoint_pending(row: DocumentInvoice) -> None:
    meta = _invoice_notes_dict(row)
    if str(meta.get("sharepoint_copy_status") or "") == "done" and str(meta.get("sharepoint_item_id") or "").strip():
        return
    _invoice_notes_write(
        row,
        {
            "sharepoint_copy_status": "pending",
            "sharepoint_copy_next_retry_at": None,
            "sharepoint_copy_last_error": None,
        },
    )


def _sharepoint_invoice_archive_target(
    *,
    year: int,
    db: Session | None = None,
) -> tuple[str, str]:
    client = SharePointClient()
    root_url = (
        get_sharepoint_url(db, ort="sharepoint_invoice_archive")
        or str(settings.sharepoint_invoice_archive_url or settings.sharepoint_import_default_url or "").strip()
    )
    if not root_url:
        raise SharePointError("sharepoint invoice archive url missing")
    root = client.resolve_shared_folder(root_url)
    if not root.drive_id or not root.id:
        raise SharePointError("sharepoint archive root could not be resolved")
    year_folder = client.ensure_child_folder(root.drive_id, root.id, str(int(year)))
    return str(root.drive_id), str(year_folder.id)


def _try_sharepoint_copy_for_invoice_document(
    db: Session,
    *,
    document: Document,
    year: int,
) -> bool:
    path = Path(str(document.file_path or ""))
    if not path.exists():
        document.sharepoint_copy_status = "failed"
        document.sharepoint_copy_last_error = "local_file_missing"
        document.sharepoint_copy_last_attempt_at = datetime.now(UTC)
        document.sharepoint_copy_next_retry_at = datetime.now(UTC) + timedelta(minutes=15)
        document.sharepoint_copy_attempts = int(document.sharepoint_copy_attempts or 0) + 1
        return False
    file_name = str(document.new_filename or document.original_filename or path.name).strip() or path.name
    local_size = path.stat().st_size
    content_hash_short = str(document.content_hash or "").strip()[:8]
    try:
        # Idempotent short-circuit: if copy is already marked done with an item id,
        # do not upload a second time for the same committed document.
        if str(document.sharepoint_copy_status or "") == "done" and str(document.sharepoint_item_id or "").strip():
            document.sharepoint_copy_last_attempt_at = datetime.now(UTC)
            document.sharepoint_copy_next_retry_at = None
            return True
        drive_id, folder_id = _sharepoint_invoice_archive_target(year=year)
        client = SharePointClient()
        existing = client.find_child_by_name(drive_id, folder_id, file_name)
        if existing is not None and not existing.is_folder:
            if existing.size is None or int(existing.size) == int(local_size):
                document.sharepoint_item_id = existing.id
                document.sharepoint_copy_status = "done"
                document.sharepoint_copy_last_error = None
                document.sharepoint_copy_last_attempt_at = datetime.now(UTC)
                document.sharepoint_copy_next_retry_at = None
                document.sharepoint_copy_attempts = int(document.sharepoint_copy_attempts or 0) + 1
                return True
            # Filename collision with different file size: upload deterministic hash-suffixed filename.
            stem = Path(file_name).stem
            suffix = Path(file_name).suffix or ".pdf"
            collision_name = f"{stem}_{content_hash_short or 'hash'}{suffix}"
            file_name = collision_name
            document.new_filename = collision_name
        uploaded = client.upload_file_to_folder(
            drive_id=drive_id,
            parent_item_id=folder_id,
            file_name=file_name,
            content=path.read_bytes(),
        )
        document.sharepoint_item_id = uploaded.id
        document.sharepoint_copy_status = "done"
        document.sharepoint_copy_last_error = None
        document.sharepoint_copy_last_attempt_at = datetime.now(UTC)
        document.sharepoint_copy_next_retry_at = None
        document.sharepoint_copy_attempts = int(document.sharepoint_copy_attempts or 0) + 1
        return True
    except Exception as exc:  # noqa: BLE001
        document.sharepoint_copy_status = "failed"
        document.sharepoint_copy_last_error = str(exc)[:600]
        document.sharepoint_copy_last_attempt_at = datetime.now(UTC)
        document.sharepoint_copy_next_retry_at = datetime.now(UTC) + timedelta(minutes=15)
        document.sharepoint_copy_attempts = int(document.sharepoint_copy_attempts or 0) + 1
        logger.warning("sharepoint invoice copy failed document_id=%s reason=%s", str(document.id), str(exc)[:240])
        return False


def _try_sharepoint_copy_for_invoice_row(
    db: Session,
    *,
    invoice: DocumentInvoice,
    year: int,
) -> bool:
    path = Path(str(invoice.file_path or ""))
    meta = _invoice_notes_dict(invoice)
    if str(meta.get("sharepoint_copy_status") or "") == "done" and str(meta.get("sharepoint_item_id") or "").strip():
        return True
    if not path.exists():
        attempts = int(meta.get("sharepoint_copy_attempts") or 0) + 1
        _invoice_notes_write(
            invoice,
            {
                "sharepoint_copy_status": "failed",
                "sharepoint_copy_last_error": "local_file_missing",
                "sharepoint_copy_last_attempt_at": datetime.now(UTC).isoformat(),
                "sharepoint_copy_next_retry_at": (datetime.now(UTC) + timedelta(minutes=15)).isoformat(),
                "sharepoint_copy_attempts": attempts,
            },
        )
        return False
    file_name = str(invoice.new_filename or invoice.original_filename or path.name).strip() or path.name
    local_size = path.stat().st_size
    content_hash_short = str(invoice.content_hash or "").strip()[:8]
    try:
        drive_id, folder_id = _sharepoint_invoice_archive_target(year=year)
        client = SharePointClient()
        existing = client.find_child_by_name(drive_id, folder_id, file_name)
        if existing is not None and not existing.is_folder:
            if existing.size is None or int(existing.size) == int(local_size):
                attempts = int(meta.get("sharepoint_copy_attempts") or 0) + 1
                _invoice_notes_write(
                    invoice,
                    {
                        "sharepoint_item_id": existing.id,
                        "sharepoint_copy_status": "done",
                        "sharepoint_copy_last_error": None,
                        "sharepoint_copy_last_attempt_at": datetime.now(UTC).isoformat(),
                        "sharepoint_copy_next_retry_at": None,
                        "sharepoint_copy_attempts": attempts,
                        "sharepoint_web_url": getattr(existing, "web_url", None),
                    },
                )
                return True
            stem = Path(file_name).stem
            suffix = Path(file_name).suffix or ".pdf"
            collision_name = f"{stem}_{content_hash_short or 'hash'}{suffix}"
            file_name = collision_name
            invoice.new_filename = collision_name
        uploaded = client.upload_file_to_folder(
            drive_id=drive_id,
            parent_item_id=folder_id,
            file_name=file_name,
            content=path.read_bytes(),
        )
        attempts = int(meta.get("sharepoint_copy_attempts") or 0) + 1
        _invoice_notes_write(
            invoice,
            {
                "sharepoint_item_id": uploaded.id,
                "sharepoint_copy_status": "done",
                "sharepoint_copy_last_error": None,
                "sharepoint_copy_last_attempt_at": datetime.now(UTC).isoformat(),
                "sharepoint_copy_next_retry_at": None,
                "sharepoint_copy_attempts": attempts,
                "sharepoint_web_url": getattr(uploaded, "web_url", None),
            },
        )
        return True
    except Exception as exc:  # noqa: BLE001
        attempts = int(meta.get("sharepoint_copy_attempts") or 0) + 1
        _invoice_notes_write(
            invoice,
            {
                "sharepoint_copy_status": "failed",
                "sharepoint_copy_last_error": str(exc)[:600],
                "sharepoint_copy_last_attempt_at": datetime.now(UTC).isoformat(),
                "sharepoint_copy_next_retry_at": (datetime.now(UTC) + timedelta(minutes=15)).isoformat(),
                "sharepoint_copy_attempts": attempts,
            },
        )
        logger.warning("sharepoint invoice copy failed invoice_id=%s reason=%s", str(invoice.id), str(exc)[:240])
        return False


def _wrong_invoice_notes_dict(row: DocumentInvoiceWrong) -> dict[str, Any]:
    return _invoice_notes_dict(row)  # type: ignore[arg-type]


def _wrong_invoice_notes_write(row: DocumentInvoiceWrong, patch: dict[str, Any]) -> None:
    _invoice_notes_write(row, patch)  # type: ignore[arg-type]


def _sharepoint_invoice_wrong_archive_target(*, year: int, db: Session | None = None) -> tuple[str, str]:
    client = SharePointClient()
    root_url = (
        get_sharepoint_url(db, ort="sharepoint_invoice_archive")
        or str(settings.sharepoint_invoice_archive_url or settings.sharepoint_import_default_url or "").strip()
    )
    if not root_url:
        raise SharePointError("sharepoint invoice archive url missing")
    root = client.resolve_shared_folder(root_url)
    if not root.drive_id or not root.id:
        raise SharePointError("sharepoint archive root could not be resolved")
    wrong_root = client.ensure_child_folder(root.drive_id, root.id, "wrong")
    year_folder = client.ensure_child_folder(root.drive_id, wrong_root.id, str(int(year)))
    return str(root.drive_id), str(year_folder.id)


def _mark_invoice_wrong_sharepoint_pending(row: DocumentInvoiceWrong) -> None:
    meta = _wrong_invoice_notes_dict(row)
    if str(meta.get("sharepoint_copy_status") or "") == "done" and str(meta.get("sharepoint_item_id") or "").strip():
        return
    _wrong_invoice_notes_write(
        row,
        {
            "sharepoint_copy_status": "pending",
            "sharepoint_copy_next_retry_at": None,
            "sharepoint_copy_last_error": None,
        },
    )


def _try_sharepoint_copy_for_invoice_wrong_row(
    db: Session,
    *,
    invoice: DocumentInvoiceWrong,
    year: int,
) -> bool:
    path = Path(str(invoice.file_path or ""))
    meta = _wrong_invoice_notes_dict(invoice)
    if str(meta.get("sharepoint_copy_status") or "") == "done" and str(meta.get("sharepoint_item_id") or "").strip():
        return True
    if not path.exists():
        attempts = int(meta.get("sharepoint_copy_attempts") or 0) + 1
        _wrong_invoice_notes_write(
            invoice,
            {
                "sharepoint_copy_status": "failed",
                "sharepoint_copy_last_error": "local_file_missing",
                "sharepoint_copy_last_attempt_at": datetime.now(UTC).isoformat(),
                "sharepoint_copy_next_retry_at": (datetime.now(UTC) + timedelta(minutes=15)).isoformat(),
                "sharepoint_copy_attempts": attempts,
            },
        )
        return False
    file_name = str(invoice.new_filename or invoice.original_filename or path.name).strip() or path.name
    local_size = path.stat().st_size
    content_hash_short = str(invoice.content_hash or "").strip()[:8]
    try:
        drive_id, folder_id = _sharepoint_invoice_wrong_archive_target(year=year)
        client = SharePointClient()
        existing = client.find_child_by_name(drive_id, folder_id, file_name)
        if existing is not None and not existing.is_folder:
            if existing.size is None or int(existing.size) == int(local_size):
                attempts = int(meta.get("sharepoint_copy_attempts") or 0) + 1
                _wrong_invoice_notes_write(
                    invoice,
                    {
                        "sharepoint_item_id": existing.id,
                        "sharepoint_copy_status": "done",
                        "sharepoint_copy_last_error": None,
                        "sharepoint_copy_last_attempt_at": datetime.now(UTC).isoformat(),
                        "sharepoint_copy_next_retry_at": None,
                        "sharepoint_copy_attempts": attempts,
                        "sharepoint_web_url": getattr(existing, "web_url", None),
                    },
                )
                return True
            stem = Path(file_name).stem
            suffix = Path(file_name).suffix or ".pdf"
            file_name = f"{stem}_{content_hash_short or 'hash'}{suffix}"
            invoice.new_filename = file_name
        uploaded = client.upload_file_to_folder(
            drive_id=drive_id,
            parent_item_id=folder_id,
            file_name=file_name,
            content=path.read_bytes(),
        )
        attempts = int(meta.get("sharepoint_copy_attempts") or 0) + 1
        _wrong_invoice_notes_write(
            invoice,
            {
                "sharepoint_item_id": uploaded.id,
                "sharepoint_copy_status": "done",
                "sharepoint_copy_last_error": None,
                "sharepoint_copy_last_attempt_at": datetime.now(UTC).isoformat(),
                "sharepoint_copy_next_retry_at": None,
                "sharepoint_copy_attempts": attempts,
                "sharepoint_web_url": getattr(uploaded, "web_url", None),
            },
        )
        return True
    except Exception as exc:  # noqa: BLE001
        attempts = int(meta.get("sharepoint_copy_attempts") or 0) + 1
        _wrong_invoice_notes_write(
            invoice,
            {
                "sharepoint_copy_status": "failed",
                "sharepoint_copy_last_error": str(exc)[:600],
                "sharepoint_copy_last_attempt_at": datetime.now(UTC).isoformat(),
                "sharepoint_copy_next_retry_at": (datetime.now(UTC) + timedelta(minutes=15)).isoformat(),
                "sharepoint_copy_attempts": attempts,
            },
        )
        logger.warning("sharepoint wrong invoice copy failed invoice_id=%s reason=%s", str(invoice.id), str(exc)[:240])
        return False


def process_pending_sharepoint_invoice_copies(
    db: Session,
    *,
    limit: int = 25,
) -> dict[str, int]:
    now = datetime.now(UTC)
    per_source_limit = max(1, min(int(limit), 200))
    doc_rows = db.execute(
        select(Document)
        .join(DocumentInvoice, DocumentInvoice.document_id == Document.id)
        .where(
            Document.deleted_at.is_(None),
            DocumentInvoice.deleted_at.is_(None),
            or_(Document.sharepoint_copy_status.is_(None), Document.sharepoint_copy_status.in_(["pending", "failed"])),
            or_(Document.sharepoint_copy_next_retry_at.is_(None), Document.sharepoint_copy_next_retry_at <= now),
        )
        .order_by(Document.updated_at.asc())
        .limit(per_source_limit)
    ).scalars().all()
    invoice_rows = db.execute(
        select(DocumentInvoice)
        .where(
            DocumentInvoice.deleted_at.is_(None),
            DocumentInvoice.document_id.is_(None),
            DocumentInvoice.file_path.is_not(None),
        )
        .order_by(DocumentInvoice.updated_at.asc())
        .limit(per_source_limit * 3)
    ).scalars().all()
    processed = 0
    failed = 0
    queued = 0
    for doc in doc_rows:
        queued += 1
        invoice_row = db.execute(
            select(DocumentInvoice)
            .where(
                DocumentInvoice.document_id == doc.id,
                DocumentInvoice.deleted_at.is_(None),
            )
            .limit(1)
        ).scalar_one_or_none()
        year = datetime.now(UTC).year
        if invoice_row and invoice_row.invoice_date:
            year = int(invoice_row.invoice_date.year)
        if _try_sharepoint_copy_for_invoice_document(db, document=doc, year=year):
            processed += 1
        else:
            failed += 1
    invoice_attempts = 0
    for invoice_row in invoice_rows:
        if invoice_attempts >= per_source_limit:
            break
        status = _invoice_sharepoint_status(invoice_row)
        if status == "done":
            continue
        if status not in {"pending", "failed", ""}:
            continue
        if not _invoice_sharepoint_retry_due(invoice_row, now=now):
            continue
        queued += 1
        invoice_attempts += 1
        year = datetime.now(UTC).year
        if invoice_row.invoice_date:
            year = int(invoice_row.invoice_date.year)
        if _try_sharepoint_copy_for_invoice_row(db, invoice=invoice_row, year=year):
            processed += 1
        else:
            failed += 1
    wrong_rows = db.execute(
        select(DocumentInvoiceWrong)
        .where(
            DocumentInvoiceWrong.deleted_at.is_(None),
            DocumentInvoiceWrong.file_path.is_not(None),
        )
        .order_by(DocumentInvoiceWrong.updated_at.asc())
        .limit(per_source_limit)
    ).scalars().all()
    wrong_attempts = 0
    for wrong_row in wrong_rows:
        if wrong_attempts >= per_source_limit:
            break
        meta = _wrong_invoice_notes_dict(wrong_row)
        status = str(meta.get("sharepoint_copy_status") or "")
        if status == "done":
            continue
        if status not in {"pending", "failed", ""}:
            continue
        queued += 1
        wrong_attempts += 1
        year = datetime.now(UTC).year
        if wrong_row.invoice_date:
            year = int(wrong_row.invoice_date.year)
        if _try_sharepoint_copy_for_invoice_wrong_row(db, invoice=wrong_row, year=year):
            processed += 1
        else:
            failed += 1
    return {"processed": int(processed), "failed": int(failed), "queued": int(queued)}


def _file_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_processable_file_attachment(meta: Any) -> bool:
    """Only non-inline file attachments are stage documents; itemAttachment thread refs are ignored."""
    if getattr(meta, "is_inline", False):
        return False
    odata_type = str(getattr(meta, "odata_type", "") or "").strip().lower()
    if odata_type and odata_type != "#microsoft.graph.fileattachment":
        return False
    name = str(getattr(meta, "name", "") or "").strip().lower()
    if name.endswith(".xml"):
        return False
    mime = str(getattr(meta, "content_type", "") or "").strip().lower()
    if mime in {"application/xml", "text/xml"}:
        return False
    return True


def _filter_processable_file_attachments(attachment_meta: list[Any] | None) -> list[Any]:
    return [row for row in (attachment_meta or []) if _is_processable_file_attachment(row)]


def _graph_processable_file_attachment_count(attachment_meta: list[Any] | None) -> int:
    return len(_filter_processable_file_attachments(attachment_meta))


def _graph_non_inline_attachment_count(attachment_meta: list[Any] | None) -> int:
    """Backward-compatible alias: count only ingestable file attachments, not thread itemAttachment refs."""
    return _graph_processable_file_attachment_count(attachment_meta)


def _stage_item_attachment_display(
    db: Session,
    *,
    item: MailStageItem,
) -> tuple[int, bool]:
    """Return (display_count, has_attachments); persisted stage rows are the display SoT."""
    persisted_count = _attachment_row_count(db, item_id=item.id)
    if persisted_count > 0:
        return persisted_count, True
    stored_count = int(item.attachment_count or 0)
    if stored_count > 0 and bool(item.has_attachments):
        return stored_count, True
    return 0, False


def _apply_graph_attachment_truth_on_item(
    db: Session,
    item: MailStageItem,
    *,
    graph_has_attachments: bool,
    attachment_meta: list[Any] | None,
) -> None:
    """Persisted rows win; Graph counts only non-inline file attachments (not thread itemAttachment refs)."""
    _ = graph_has_attachments
    graph_count = _graph_processable_file_attachment_count(attachment_meta)
    persisted_count = _attachment_row_count(db, item_id=item.id)
    display_count = max(graph_count, persisted_count)
    item.has_attachments = display_count > 0
    item.attachment_count = display_count


def _repair_stale_item_attachment_flags(db: Session, *, item: MailStageItem) -> tuple[int, bool]:
    """Normalize stale Graph flags (e.g. itemAttachment-only replies) from persisted rows."""
    persisted_count = _attachment_row_count(db, item_id=item.id)
    display_count = persisted_count
    has_attachments = persisted_count > 0
    if not has_attachments and (bool(item.has_attachments) or int(item.attachment_count or 0) > 0):
        item.has_attachments = False
        item.attachment_count = 0
    elif item.has_attachments != has_attachments or int(item.attachment_count or 0) != display_count:
        item.has_attachments = has_attachments
        item.attachment_count = display_count
    return display_count, has_attachments


def _attachment_row_count(db: Session, *, item_id: UUID) -> int:
    return int(
        db.execute(
            select(func.count(MailStageAttachment.id)).where(
                MailStageAttachment.mail_stage_item_id == item_id,
                MailStageAttachment.deleted_at.is_(None),
            )
        ).scalar_one()
        or 0
    )


def _commit_included_attachment_clause() -> Any:
    return or_(
        MailStageAttachment.exclude_from_commit.is_(False),
        MailStageAttachment.exclude_from_commit.is_(None),
    )


def _attachment_ocr_counters(db: Session, *, item_id: UUID) -> dict[str, int]:
    rows = db.execute(
        select(MailStageAttachment.ocr_status, func.count(MailStageAttachment.id))
        .where(
            MailStageAttachment.mail_stage_item_id == item_id,
            MailStageAttachment.deleted_at.is_(None),
        )
        .group_by(MailStageAttachment.ocr_status)
    ).all()
    by_status = {str(status or "queued"): int(count) for status, count in rows}
    total = int(sum(by_status.values()))
    done = int(by_status.get("done") or 0)
    failed = int(by_status.get("failed") or 0)
    processing = int(by_status.get("processing") or 0)
    queued = int(by_status.get("queued") or 0)
    return {
        "total": total,
        "done": done,
        "failed": failed,
        "processing": processing,
        "queued": queued,
        "ready": 1 if ((total == 0) or (done == total and failed == 0)) else 0,
    }


def _mail_state_from_enrichment_stats(
    *,
    stats: dict[str, int],
    has_attachments: bool,
) -> tuple[str, str]:
    if not has_attachments:
        return "no_documents", "no_attachments_text_first"
    if int(stats.get("ready") or 0) > 0:
        return "ready_for_review", "ocr_ready"
    pending_total = int(stats.get("queued") or 0) + int(stats.get("processing") or 0) + int(stats.get("failed") or 0)
    pending_without_text = int(stats.get("pending_without_text") or 0)
    text_ready = int(stats.get("text_ready") or 0)
    if pending_without_text > 0:
        return "ocr_processing", "pending_without_textread"
    if text_ready > 0 and pending_total > 0:
        return "text_ready_but_attachment_backlog", "textready_backlog"
    if pending_total > 0:
        return "attachment_backlog", "pending_processing"
    return "ready_for_review", "ocr_ready"


INGEST_VISION_OCR_TIMEOUT_SECONDS = 90


def _run_ingest_scan_ocr(
    payload: bytes,
    attachment_name: str,
    *,
    contractor_hint: str | None,
    file_size_bytes: int | None = None,
    mime_type: str | None = None,
) -> tuple[str | None, str | None, list[str]]:
    """Run local OCR then optional vision during ingest (text-first gate enforced)."""
    from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout

    flags: list[str] = []
    gate = should_run_vision(text_original=None, text_german=None)
    flags.append(f"vision_gate:{gate.reason_code}")
    if not gate.should_run_vision:
        return None, None, flags
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                run_scan_ocr_fallback,
                payload,
                attachment_name or "attachment.pdf",
                contractor_hint=contractor_hint,
                text_original=None,
                text_german=None,
                file_size_bytes=file_size_bytes,
                mime_type=mime_type,
            )
            scan = future.result(timeout=INGEST_VISION_OCR_TIMEOUT_SECONDS)
        flags.extend(list(scan.flags or []))
        text = (scan.ocr_text or "").strip()[:100000] or None
        translation = (scan.translation_de or "").strip()[:100000] or None
        if scan.used_fallback:
            flags.append("vision_fallback_used")
        if scan.error and not text:
            if not any(str(f).startswith("vision_error:") for f in flags) and not any(
                str(f).startswith("local_ocr_error:") for f in flags
            ):
                flags.append(f"scan_ocr_error:{str(scan.error)[:80]}")
        if text:
            if scan.local_used and not scan.vision_used:
                flags.append("local_ocr_ingest")
            elif scan.vision_used:
                flags.append("vision_ingest_ocr")
        return text, translation, flags
    except FuturesTimeout:
        flags.append("vision_ingest_timeout")
        logger.warning("ingest_scan_ocr_timeout attachment=%s", attachment_name)
        return None, None, flags
    except Exception as exc:
        flags.append(f"vision_ingest_failed:{type(exc).__name__}")
        logger.exception("ingest_scan_ocr_failed attachment=%s", attachment_name)
        return None, None, flags


def _run_ingest_vision_ocr(
    payload: bytes,
    attachment_name: str,
    *,
    contractor_hint: str | None,
) -> tuple[str | None, str | None, list[str]]:
    """Backward-compatible alias for ingest scan OCR."""
    return _run_ingest_scan_ocr(
        payload,
        attachment_name,
        contractor_hint=contractor_hint,
    )


def _sync_item_attachments_after_item_patch(
    db: Session,
    *,
    item: MailStageItem,
    patch: dict[str, Any],
) -> None:
    """Keep attachment classification/preview in sync after manual item edits."""
    manual_classification = "classification_type" in patch and patch.get("classification_type") is not None
    entity_touched = any(key in patch for key in ("entity_kind", "prematch_entity_id", "prematch_label"))
    if not manual_classification and not entity_touched:
        return

    attachments = list_stage_attachments(db, item_id=item.id)
    if entity_touched:
        from app.services.matchers.email_bool import sync_mail_classification_from_entity

        sync_mail_classification_from_entity(item, db=db, force=True)
        if attachments:
            _recompute_item_classification_aggregate(db, item)

    item_code = _effective_doc_type_code(item.classification_type or "")
    invoice_like = item_code in INVOICE_CLASSIFICATIONS
    multi_attachment = len(attachments) > 1
    for att in attachments:
        features = dict(att.extracted_features or {})
        flags = list(features.get("analysis_flags") or [])
        hint = str(features.get("classification_hint") or att.extracted_classification or "").strip()
        if (
            manual_classification
            and not multi_attachment
            and item_code
            and item_code not in {"other", "other_proof", "su_scheine"}
        ):
            if not hint or hint == "other" or _effective_doc_type_code(hint) != item_code:
                features["classification_hint"] = item.classification_type
                att.extracted_classification = item.classification_type
                candidates = dict(features.get("classification_candidates") or {})
                candidates["final"] = item.classification_type
                candidates["reason"] = "manual_classification_sync"
                candidates["manual_override"] = item.classification_type
                features["classification_candidates"] = candidates
                if "manual_classification_sync" not in flags:
                    flags.append("manual_classification_sync")
        if invoice_like or entity_touched:
            _refresh_attachment_preview_cache(db, item=item, att=att)
        features["analysis_flags"] = flags[-20:]
        att.extracted_features = features
        db.flush()


def _ingest_stage_item_attachments(
    db: Session,
    *,
    client: GraphMailClient,
    item: MailStageItem,
    attachment_meta: list[Any] | None = None,
) -> dict[str, int]:
    meta_rows = attachment_meta if attachment_meta is not None else client.list_attachments(item.mailbox, item.message_id)
    existing_hashes = set(
        db.execute(
            select(MailStageAttachment.file_hash).where(
                MailStageAttachment.mail_stage_item_id == item.id,
                MailStageAttachment.deleted_at.is_(None),
            )
        ).scalars().all()
    )
    downloaded = 0
    failed = 0
    skipped_inline = 0
    skipped_non_file = 0
    skipped_duplicate = 0

    for meta in meta_rows:
        if getattr(meta, "is_inline", False):
            skipped_inline += 1
            continue
        if getattr(meta, "odata_type", None) and str(meta.odata_type).lower() != "#microsoft.graph.fileattachment":
            skipped_non_file += 1
            continue

        attachment_name_raw = str(getattr(meta, "name", "") or "").strip()
        if attachment_name_raw.lower().endswith(".xml"):
            skipped_non_file += 1
            continue
        mime_raw = str(getattr(meta, "content_type", "") or "").strip().lower()
        if mime_raw in {"application/xml", "text/xml"}:
            skipped_non_file += 1
            continue
        size_hint = int(getattr(meta, "size", 0) or 0)
        if _is_attachment_noise(attachment_name_raw, mime_raw, size_hint):
            skipped_inline += 1
            logger.debug(
                "mail-stage attachment noise-skip mailbox=%s message_id=%s name=%s mime=%s size=%d",
                item.mailbox,
                item.message_id,
                attachment_name_raw,
                mime_raw,
                size_hint,
            )
            continue

        attachment_name = _sanitize_attachment_filename(attachment_name_raw, "attachment.bin")

        try:
            payload = client.download_file_attachment_bytes(item.mailbox, item.message_id, meta.id)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            logger.warning(
                "mail-stage attachment download failed mailbox=%s message_id=%s attachment_id=%s name=%s reason=%s",
                item.mailbox,
                item.message_id,
                getattr(meta, "id", None),
                getattr(meta, "name", None),
                str(exc)[:240],
            )
            continue

        archive_name = attachment_name or meta.name or "attachment.bin"
        candidates = expand_attachment_candidates(
            attachment_name=archive_name,
            mime_type=meta.content_type,
            payload=payload,
        )
        if not candidates:
            failed += 1
            logger.warning(
                "mail-stage attachment produced no ingest candidates mailbox=%s message_id=%s name=%s",
                item.mailbox,
                item.message_id,
                archive_name,
            )
            continue

        for candidate in candidates:
            attachment_name = candidate.attachment_name
            payload = candidate.payload
            candidate_mime = candidate.mime_type or meta.content_type
            zip_source_archive = candidate.zip_source_archive

            existing_att = db.execute(
                select(MailStageAttachment)
                .where(
                    MailStageAttachment.mail_stage_item_id == item.id,
                    MailStageAttachment.deleted_at.is_(None),
                    MailStageAttachment.attachment_name == attachment_name,
                )
                .limit(1)
            ).scalar_one_or_none()
            if existing_att is not None and Path(str(existing_att.storage_path or "")).exists():
                if (
                    str(existing_att.ocr_status or "") in {"queued", "failed"}
                    and bool(existing_att.text_is_empty)
                    and not str(existing_att.ocr_text or "").strip()
                ):
                    existing_att.ocr_status = "queued"
                skipped_duplicate += 1
                continue

            sha = _file_hash(payload)
            if sha in existing_hashes:
                skipped_duplicate += 1
                continue

            storage_path = _store_bytes(item.mailbox, item.message_id, attachment_name, payload)
            existing_doc = db.execute(
                select(Document.id)
                .where(
                    Document.content_hash == sha,
                    Document.deleted_at.is_(None),
                )
                .order_by(Document.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()
            duplicate_stage = db.execute(
                select(MailStageAttachment.id)
                .where(
                    MailStageAttachment.file_hash == sha,
                    MailStageAttachment.mail_stage_item_id != item.id,
                    MailStageAttachment.deleted_at.is_(None),
                )
                .order_by(MailStageAttachment.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()

            hash_seen_before_count = int(
                db.execute(
                    select(func.count(MailStageAttachment.id)).where(
                        MailStageAttachment.file_hash == sha,
                        MailStageAttachment.deleted_at.is_(None),
                    )
                ).scalar_one()
                or 0
            )
            dedupe_scope = "new"
            if existing_doc:
                dedupe_scope = "documents_table"
            elif duplicate_stage:
                dedupe_scope = "cross_item"

            mime_low = str(candidate_mime or "").lower()
            name_low = str(attachment_name).lower()
            initial_text: str | None = None
            initial_translation_de: str | None = None
            ingest_flags: list[str] = []
            vision_attempted = False
            initial_office_features: dict[str, Any] = {}
            working_payload = payload
            working_name = attachment_name
            working_mime = candidate_mime
            if is_office_document(mime_type=candidate_mime, filename=attachment_name):
                working_path, office_patch, office_flags = _prepare_office_working_file(
                    source_path=Path(storage_path),
                    attachment_name=attachment_name,
                    mime_type=candidate_mime,
                )
                initial_office_features.update(office_patch)
                ingest_flags.extend(office_flags)
                if working_path.exists() and working_path.suffix.lower() == ".pdf":
                    working_payload = working_path.read_bytes()
                    working_name = working_path.name
                    working_mime = "application/pdf"
                    name_low = working_name.lower()
                    mime_low = "application/pdf"
            elif is_raster_image_document(mime_type=candidate_mime, filename=attachment_name):
                working_path, image_patch, image_flags = _prepare_image_working_file(
                    source_path=Path(storage_path),
                    attachment_name=attachment_name,
                    mime_type=candidate_mime,
                )
                initial_office_features.update(image_patch)
                ingest_flags.extend(image_flags)
                if working_path.exists() and working_path.suffix.lower() == ".pdf":
                    working_payload = working_path.read_bytes()
                    working_name = working_path.name
                    working_mime = "application/pdf"
                    name_low = working_name.lower()
                    mime_low = "application/pdf"
            if name_low.endswith(".pdf") or "pdf" in mime_low:
                try:
                    quick_text = (extract_text_from_pdf_bytes(working_payload) or "").strip()
                    if pdf_textlayer_looks_garbled(quick_text):
                        ingest_flags.append("pdf_textlayer_garbage")
                    if text_is_usable(
                        quick_text,
                        file_size_bytes=len(working_payload),
                        mime_type=working_mime,
                        filename=working_name,
                    ):
                        initial_text = quick_text[:100000]
                except Exception:
                    initial_text = None
                if not initial_text:
                    vision_attempted = True
                    vision_text, vision_de, vision_flags = _run_ingest_scan_ocr(
                        working_payload,
                        working_name,
                        contractor_hint=item.prematch_label or item.sender_name,
                        file_size_bytes=len(working_payload),
                        mime_type=working_mime,
                    )
                    ingest_flags.extend(vision_flags)
                    if vision_text:
                        initial_text = vision_text
                        initial_translation_de = vision_de
            elif is_office_document(mime_type=candidate_mime, filename=attachment_name):
                ingest_flags.append("office_convert_pending_or_failed")
            elif is_raster_image_document(mime_type=candidate_mime, filename=attachment_name):
                ingest_flags.append("image_convert_pending_or_failed")
            if initial_text and not initial_translation_de:
                if _text_is_already_german(initial_text):
                    initial_translation_de = initial_text
                else:
                    initial_translation_de = (translate_to_german(initial_text) or "")[:100000] or None
            initial_features = _extract_attachment_features(
                attachment_name=attachment_name,
                ocr_text=initial_text,
                translation_text_de=initial_translation_de,
                sender_email=item.sender_email,
                sender_name=item.sender_name,
                subject_hint=item.subject,
                body_hint=stage_item_mail_body_text(item),
                learning_proposal=None,
                db=db,
                entity_kind=item.entity_kind,
                mail_direction=_stage_item_direction(item),
                mail_classification=(
                    str(dict(item.matching_reasons or {}).get("mail_classification") or "").strip() or None
                ),
            )
            initial_features["dedupe_scope"] = dedupe_scope
            initial_features["hash_seen_before_count"] = hash_seen_before_count
            initial_flags = list(initial_features.get("analysis_flags") or [])
            initial_flags.append("ingest_preclassification")
            if zip_source_archive:
                initial_features["zip_source_archive"] = zip_source_archive
                initial_features["zip_extracted"] = True
                initial_flags.append("zip_extracted")
            if initial_text and "vision_ingest_ocr" not in ingest_flags:
                initial_flags.append("pdf_textlayer_detected")
            for flag in ingest_flags:
                if flag not in initial_flags:
                    initial_flags.append(flag)
            initial_features["analysis_flags"] = initial_flags[-20:]
            initial_features["translation_text_de"] = initial_translation_de
            initial_features["invoices_text_original"] = initial_text
            initial_features["invoice_text_german"] = initial_translation_de
            initial_features.update(initial_office_features)
            initial_classification_ready = bool(str(initial_features.get("classification_hint") or "").strip())
            has_text = text_is_usable(
                initial_text,
                text_german=initial_translation_de,
                file_size_bytes=len(working_payload),
                mime_type=working_mime,
                filename=working_name,
            )
            text_is_empty = not has_text
            vision_done = has_text and vision_attempted
            initial_features["pipeline_state"] = {
                "overall_percent": 100 if (has_text and initial_classification_ready) else (70 if has_text else 0),
                "current_step": "finalize" if (has_text and initial_classification_ready) else ("classification" if has_text else "text_extraction"),
                "stages": {
                    "text_extraction": {"status": "done" if has_text else ("failed" if vision_attempted else "pending"), "percent": 100 if has_text else 0},
                    "classification": {"status": "done" if initial_classification_ready else "pending", "percent": 100 if initial_classification_ready else 0},
                    "vision": {"status": "done" if vision_done else ("skipped" if has_text and not vision_attempted else ("failed" if vision_attempted else "pending")), "percent": 100 if (vision_done or (has_text and not vision_attempted)) else 0},
                },
                "contract": {
                    "text_ready": has_text,
                    "classification_ready": initial_classification_ready,
                    "needs_text_extraction": not has_text,
                    "needs_classification": not initial_classification_ready,
                    "vision_needed": not has_text and not vision_attempted,
                    "analysis_status": "ready" if (has_text and initial_classification_ready) else "pending",
                },
            }
            try:
                stat = Path(storage_path).stat()
                ingest_fingerprint = hashlib.sha256(
                    f"{sha}|{storage_path}|{stat.st_size}|{stat.st_mtime_ns}".encode("utf-8")
                ).hexdigest()
            except Exception:
                ingest_fingerprint = hashlib.sha256(f"{sha}|{storage_path}".encode("utf-8")).hexdigest()
            initial_features["analysis_checkpoint"] = {
                "source_fingerprint": ingest_fingerprint,
                "result_status": "pending",
                "updated_at": datetime.now(UTC).isoformat(),
            }

            if has_text:
                ocr_status = "done"
            elif vision_attempted:
                ocr_status = "failed"
            elif name_low.endswith(".pdf") or "pdf" in mime_low:
                ocr_status = "failed"
            else:
                ocr_status = "queued"

            db.add(
                MailStageAttachment(
                    mail_stage_item_id=item.id,
                    attachment_name=attachment_name,
                    mime_type=candidate_mime,
                    size_bytes=len(payload),
                    file_hash=sha,
                    storage_path=storage_path,
                    ocr_text=initial_text,
                    ocr_status=ocr_status,
                    text_is_empty=text_is_empty,
                    extracted_features=initial_features,
                    extracted_classification=initial_features.get("classification_hint"),
                    existing_document_id=str(existing_doc) if existing_doc else None,
                    is_duplicate=bool(existing_doc or duplicate_stage),
                )
            )
            existing_hashes.add(sha)
            downloaded += 1

    persisted_count = len(existing_hashes)
    if persisted_count == 0 and meta_rows:
        logger.warning(
            "mail-stage item has graph attachment metadata but no persisted files mailbox=%s message_id=%s",
            item.mailbox,
            item.message_id,
        )

    # Forward-Guard: _pNN-Geschwister-Anhänge für Nicht-Timesheet-Typen ausschließen.
    # Verhindert, dass neu ingested Split-PDF-Fragmente aus alten Pipelines committed werden.
    _auto_exclude_split_fragment_siblings(db, item=item)

    return {
        "listed": len(meta_rows),
        "stored": downloaded,
        "failed": failed,
        "skipped_inline": skipped_inline,
        "skipped_non_file": skipped_non_file,
        "skipped_duplicate": skipped_duplicate,
    }


def _auto_exclude_split_fragment_siblings(db: Session, *, item: MailStageItem) -> None:
    """Markiert _pNN-Anhänge (N>=2, oder N>=1 wenn Original vorhanden) als
    exclude_from_commit=True, solange der Dokumenttyp kein Timesheet ist.

    Verhindert, dass Split-PDF-Fragmente versehentlich als eigenständige
    Dokumente committed werden.
    """
    import re as _re

    _split_pat = _re.compile(r'^(.+)_p(\d+)(\.[^.]+)$', _re.IGNORECASE)
    _timesheet_codes = {
        "subcontractor_timesheet", "customer_timesheet",
        "timesheet", "stundenzettel", "stundennachweis", "stundenabrechnung",
    }

    all_atts = db.execute(
        select(MailStageAttachment).where(
            MailStageAttachment.mail_stage_item_id == item.id,
            MailStageAttachment.deleted_at.is_(None),
        )
    ).scalars().all()

    if not all_atts:
        return

    name_set = {str(a.attachment_name or "").lower() for a in all_atts}

    for att in all_atts:
        if att.exclude_from_commit:
            continue
        fname = str(att.attachment_name or "")
        m = _split_pat.match(fname)
        if not m:
            continue
        base, page_nr_str, ext = m.group(1), m.group(2), m.group(3)
        page_nr = int(page_nr_str)
        # Timesheet-Typen von Guard ausschließen (mehrseitige Abrechnungen ok)
        doc_code = str(att.extracted_classification or "").strip().lower()
        if doc_code in _timesheet_codes:
            continue
        parent_exists = (base.lower() + ext.lower()) in name_set
        if parent_exists or page_nr >= 2:
            att.exclude_from_commit = True
            att.exclude_reason_code = "auto_split_sibling"
            db.flush()
            logger.debug(
                "auto_exclude_split_fragment item_id=%s att='%s' page=%d parent=%s",
                item.id, fname, page_nr, parent_exists,
            )


# Inline Tesseract OCR budget for split child pages; remaining pages are created
# queued and picked up by Step-6 / deferred enrichment to avoid ingest timeouts.
_TIMESHEET_SPLIT_INLINE_OCR_BUDGET = 10
_TIMESHEET_HINT_CODES = {
    "subcontractor_timesheet",
    "customer_timesheet",
    "timesheet",
    "stundenzettel",
    "stundennachweis",
    "stundenabrechnung",
}


def _split_timesheet_bundles_for_item(db: Session, item: MailStageItem) -> dict[str, int]:
    """Split multi-page timesheet PDFs into one child attachment per page.

    One page == one subcontractor unit, so each child gets its own
    classification/extraction/form. The bundle parent is kept but excluded from
    commit. Non-timesheet PDFs and invoice-attachment collisions are untouched.
    """
    from app.services.local_ocr import run_local_tesseract_ocr
    from app.services.matchers import timesheet_subtype
    from app.services.pdf_page_split import pdf_page_count, split_pdf_to_single_pages

    attachments = db.execute(
        select(MailStageAttachment).where(
            MailStageAttachment.mail_stage_item_id == item.id,
            MailStageAttachment.deleted_at.is_(None),
        )
    ).scalars().all()
    existing_hashes = {a.file_hash for a in attachments if a.file_hash}

    split_parents = 0
    child_pages = 0
    inline_ocr_used = 0

    for att in attachments:
        feats = dict(att.extracted_features or {})
        if feats.get("timesheet_split_child") or feats.get("timesheet_bundle_parent"):
            continue
        name_low = str(att.attachment_name or "").lower()
        mime_low = str(att.mime_type or "").lower()
        if not (name_low.endswith(".pdf") or "pdf" in mime_low):
            continue
        path = Path(str(att.storage_path or ""))
        if not path.exists():
            continue
        try:
            payload = path.read_bytes()
        except Exception:  # noqa: BLE001
            continue
        if pdf_page_count(payload) <= 1:
            continue

        text = str(att.ocr_text or feats.get("invoices_text_original") or "")
        subtype_result = timesheet_subtype.detect_subtype(
            text,
            mime_type=att.mime_type,
            source_folder=item.source_folder_name or item.source_folder_path,
            db=db,
        )
        hint = str(att.extracted_classification or feats.get("classification_hint") or "").lower()
        is_timesheet = bool(subtype_result.subtype) or hint in _TIMESHEET_HINT_CODES
        if subtype_result.is_invoice_attachment_collision or not is_timesheet:
            continue

        page_blobs = split_pdf_to_single_pages(payload)
        if len(page_blobs) <= 1:
            continue

        group_id = str(att.id)
        stem = re.sub(r"\.pdf$", "", str(att.attachment_name or "page"), flags=re.IGNORECASE)
        page_created = 0
        for idx, page_bytes in enumerate(page_blobs):
            sha = _file_hash(page_bytes)
            if sha in existing_hashes:
                continue
            child_name = f"{stem}_p{idx + 1:02d}.pdf"
            storage_path = _store_bytes(item.mailbox, item.message_id, child_name, page_bytes)

            page_text: str | None = None
            ocr_status = "queued"
            if inline_ocr_used < _TIMESHEET_SPLIT_INLINE_OCR_BUDGET:
                ocr = run_local_tesseract_ocr(page_bytes, child_name, max_pages=1)
                inline_ocr_used += 1
                page_text = (ocr.text or "").strip() or None
                ocr_status = "done" if page_text else "failed"

            child_feats = _extract_attachment_features(
                attachment_name=child_name,
                ocr_text=page_text,
                sender_email=item.sender_email,
                sender_name=item.sender_name,
                subject_hint=item.subject,
                body_hint=stage_item_mail_body_text(item),
                db=db,
                entity_kind=item.entity_kind,
                mail_direction=_stage_item_direction(item),
            )
            child_feats["timesheet_split_child"] = True
            child_feats["document_group_id"] = group_id
            child_feats["page_index"] = idx
            child_feats["page_count"] = len(page_blobs)
            child_feats["parent_attachment_id"] = group_id
            child_feats["invoices_text_original"] = page_text
            child_flags = list(child_feats.get("analysis_flags") or [])
            child_flags.append("timesheet_split_child")
            child_feats["analysis_flags"] = child_flags[-20:]

            db.add(
                MailStageAttachment(
                    mail_stage_item_id=item.id,
                    attachment_name=child_name,
                    mime_type="application/pdf",
                    size_bytes=len(page_bytes),
                    file_hash=sha,
                    storage_path=storage_path,
                    ocr_text=page_text,
                    ocr_status=ocr_status,
                    text_is_empty=not bool(page_text),
                    extracted_features=child_feats,
                    extracted_classification=child_feats.get("classification_hint"),
                )
            )
            existing_hashes.add(sha)
            page_created += 1
            child_pages += 1

        if page_created:
            parent_feats = dict(att.extracted_features or {})
            parent_feats["timesheet_bundle_parent"] = True
            parent_feats["timesheet_split_pages"] = page_created
            att.extracted_features = parent_feats
            att.exclude_from_commit = True
            att.exclude_reason_code = "timesheet_bundle_parent"
            split_parents += 1

    if child_pages:
        db.flush()
    return {"split_parents": split_parents, "child_pages": child_pages}


def split_stage_attachment_pages(
    db: Session,
    *,
    attachment_id: UUID,
    document_type_code: str | None = None,
) -> dict[str, Any]:
    """Split a multi-page PDF stage attachment into one child attachment per page.

    This is a MANUAL user-initiated action (not automatic on ingest). Any multi-page
    PDF attachment can be split regardless of doc-type. The parent is excluded from
    commit; each child is stored, OCR-extracted (text-first, OCR only when no text),
    and re-classified. If document_type_code is provided it is preselected as the
    classification hint on all children.

    Returns the refreshed list of attachments for the parent stage item.
    """
    from app.services.local_ocr import run_local_tesseract_ocr
    from app.services.pdf_page_split import pdf_page_count, split_pdf_to_single_pages
    from app.services.text_extraction import extract_text_from_pdf_bytes

    att = db.get(MailStageAttachment, attachment_id)
    if not att or att.deleted_at is not None:
        raise ValueError("Attachment not found")
    item = db.get(MailStageItem, att.mail_stage_item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")

    name_low = str(att.attachment_name or "").lower()
    mime_low = str(att.mime_type or "").lower()
    if not (name_low.endswith(".pdf") or "pdf" in mime_low):
        raise ValueError("not_a_pdf")

    path = Path(str(att.storage_path or ""))
    if not path.exists():
        raise ValueError("attachment_file_missing")

    payload = path.read_bytes()
    if pdf_page_count(payload) <= 1:
        raise ValueError("pdf_is_single_page")

    page_blobs = split_pdf_to_single_pages(payload)
    if len(page_blobs) <= 1:
        raise ValueError("pdf_split_produced_no_pages")

    existing_hashes = {
        a.file_hash
        for a in db.execute(
            select(MailStageAttachment).where(
                MailStageAttachment.mail_stage_item_id == item.id,
                MailStageAttachment.deleted_at.is_(None),
            )
        ).scalars().all()
        if a.file_hash
    }

    group_id = str(att.id)
    stem = re.sub(r"\.pdf$", "", str(att.attachment_name or "page"), flags=re.IGNORECASE)
    page_created = 0

    for idx, page_bytes in enumerate(page_blobs):
        sha = _file_hash(page_bytes)
        if sha in existing_hashes:
            continue
        child_name = f"{stem}_p{idx + 1:02d}.pdf"
        storage_path = _store_bytes(item.mailbox, item.message_id, child_name, page_bytes)

        # Text-first: try native text layer before OCR
        page_text: str | None = None
        ocr_status = "queued"
        try:
            extracted = extract_text_from_pdf_bytes(page_bytes)
            page_text = (extracted or "").strip() or None
            if page_text:
                ocr_status = "done"
        except Exception:  # noqa: BLE001
            pass
        # OCR only when no usable text
        if not page_text:
            try:
                ocr = run_local_tesseract_ocr(page_bytes, child_name, max_pages=1)
                page_text = (ocr.text or "").strip() or None
                ocr_status = "done" if page_text else "failed"
            except Exception:  # noqa: BLE001
                pass

        child_feats = _extract_attachment_features(
            attachment_name=child_name,
            ocr_text=page_text,
            sender_email=item.sender_email,
            sender_name=item.sender_name,
            subject_hint=item.subject,
            body_hint=stage_item_mail_body_text(item),
            db=db,
            entity_kind=item.entity_kind,
            mail_direction=_stage_item_direction(item),
        )
        child_feats["split_child"] = True
        child_feats["document_group_id"] = group_id
        child_feats["page_index"] = idx
        child_feats["page_count"] = len(page_blobs)
        child_feats["parent_attachment_id"] = group_id
        child_feats["invoices_text_original"] = page_text

        # Allow caller to preselect the doc-type for all child pages
        effective_hint = document_type_code or child_feats.get("classification_hint")
        if document_type_code:
            child_feats["classification_hint"] = document_type_code

        child_flags = list(child_feats.get("analysis_flags") or [])
        child_flags.append("manual_split_child")
        child_feats["analysis_flags"] = child_flags[-20:]

        db.add(
            MailStageAttachment(
                mail_stage_item_id=item.id,
                attachment_name=child_name,
                mime_type="application/pdf",
                size_bytes=len(page_bytes),
                file_hash=sha,
                storage_path=storage_path,
                ocr_text=page_text,
                ocr_status=ocr_status,
                text_is_empty=not bool(page_text),
                extracted_features=child_feats,
                extracted_classification=effective_hint,
            )
        )
        existing_hashes.add(sha)
        page_created += 1

    if page_created:
        parent_feats = dict(att.extracted_features or {})
        parent_feats["split_bundle_parent"] = True
        parent_feats["split_pages"] = page_created
        att.extracted_features = parent_feats
        att.exclude_from_commit = True
        att.exclude_reason_code = "split_bundle_parent"
        db.flush()

    db.commit()
    return {
        "stage_item_id": str(item.id),
        "pages_created": page_created,
        "total_pages": len(page_blobs),
        "parent_attachment_id": str(att.id),
    }


def _folder_path_map(client: GraphMailClient, mailbox: str) -> dict[str, str]:
    folders = client.list_mail_folders(mailbox)
    by_id = {f.id: f for f in folders if f.id}
    cache: dict[str, str] = {}

    def resolve(folder_id: str | None) -> str:
        if not folder_id:
            return ""
        if folder_id in cache:
            return cache[folder_id]
        node = by_id.get(folder_id)
        if not node:
            cache[folder_id] = ""
            return ""
        parent_path = resolve(node.parent_folder_id)
        cur = node.display_name or folder_id
        path = f"{parent_path}/{cur}" if parent_path else cur
        cache[folder_id] = path
        return path

    for folder_id in by_id:
        resolve(folder_id)
    return cache


def _folder_path_blocked(folder_path: str, blocked_names: set[str]) -> bool:
    if not blocked_names:
        return False
    path_parts = [part for part in (folder_path or "").split("/") if part]
    normalized_parts = {_normalize(part) for part in path_parts}
    blocked_normalized = {_normalize(name) for name in blocked_names if str(name or "").strip()}
    return bool(normalized_parts.intersection(blocked_normalized))


def _mail_folder_row_blocked(
    *,
    source_folder_path: str | None,
    source_folder_name: str | None = None,
    blocked_names: set[str] | None = None,
) -> bool:
    """True when a stage/queue row belongs to a blocked folder (Postausgang/Sent)."""
    blocked = blocked_names if blocked_names is not None else set(settings.ms_graph_mail_folder_blocklist_names)
    if not blocked:
        return False
    if _folder_path_blocked(source_folder_path or "", blocked):
        return True
    if _folder_path_blocked(source_folder_name or "", blocked):
        return True
    return False


def _filter_blocked_folder_ids(
    folder_ids: list[str],
    path_map: dict[str, str],
    *,
    blocked_names: set[str],
) -> list[str]:
    if not blocked_names:
        return folder_ids
    return [
        folder_id
        for folder_id in folder_ids
        if not _folder_path_blocked(path_map.get(folder_id) or "", blocked_names)
    ]


def _allowed_folder_scope(
    client: GraphMailClient,
    mailbox: str,
) -> tuple[list[str], dict[str, str]]:
    path_map = _folder_path_map(client, mailbox)
    allow_mode = (settings.ms_graph_mail_folder_scope_mode or "allowlist").strip().lower()
    allowed_names = {_normalize(name) for name in settings.ms_graph_mail_folder_allowlist_names}
    blocked_names = set(settings.ms_graph_mail_folder_blocklist_names)

    if allow_mode != "allowlist" or not allowed_names:
        ids = [folder_id for folder_id in path_map if folder_id]
    else:
        ids = []
        for folder_id, folder_path in path_map.items():
            if not folder_id:
                continue
            path_parts = [part for part in (folder_path or "").split("/") if part]
            normalized_parts = {_normalize(part) for part in path_parts}
            if normalized_parts.intersection(allowed_names):
                ids.append(folder_id)

    return _filter_blocked_folder_ids(ids, path_map, blocked_names=blocked_names), path_map


def _parse_received(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return None


def get_or_create_mailbox_state(db: Session, *, mailbox: str) -> MailStageMailboxState:
    row = db.execute(
        select(MailStageMailboxState)
        .where(MailStageMailboxState.mailbox == mailbox)
        .order_by(MailStageMailboxState.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row:
        return row
    row = MailStageMailboxState(mailbox=mailbox)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def preflight_mailbox(mailbox: str) -> dict[str, Any]:
    client = GraphMailClient()
    client.preflight(mailbox)
    return {"ok": True, "mailbox": mailbox, "detail": "Mailbox erreichbar und berechtigt"}


def run_mailbox_live_read_test(mailbox: str, *, top: int = 25) -> dict[str, Any]:
    started = time.perf_counter()
    client = GraphMailClient()
    folder_ids = client.resolve_allowed_folder_ids(mailbox)
    if not folder_ids:
        return {
            "mailbox": mailbox,
            "folder_id": None,
            "folder_path": None,
            "top": int(top),
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "messages_read": 0,
            "with_attachments": 0,
        }
    folder_id = folder_ids[0]
    page = client.list_folder_messages_page(mailbox, folder_id=folder_id, top=min(max(int(top), 1), 100))
    messages = list(page.messages or [])
    with_attachments = sum(1 for msg in messages if bool(getattr(msg, "has_attachments", False)))
    duration_ms = int((time.perf_counter() - started) * 1000)
    return {
        "mailbox": mailbox,
        "folder_id": folder_id,
        "folder_path": None,
        "top": int(top),
        "duration_ms": duration_ms,
        "messages_read": len(messages),
        "with_attachments": with_attachments,
    }


def _ensure_run_live_state(*, run_id: UUID, mailbox: str, started_at: datetime | None = None) -> dict[str, Any]:
    key = str(run_id)
    with _RUN_LIVE_LOCK:
        state = _RUN_LIVE_LOG.get(key)
        if state is None:
            now = datetime.now(UTC)
            state = {
                "run_id": key,
                "mailbox": mailbox,
                "started_at": started_at or now,
                "first_mail_latency_ms": None,
                "last_event_at": now,
                "phase_reason": "starting_ingest",
                "currently_processing_message_id": None,
                "messages": {},
                "messages_read": 0,
                "list_seq_counter": 0,
            }
            _RUN_LIVE_LOG[key] = state
        return state


def _live_phase_reason(*, run_id: UUID, mailbox: str, reason: str) -> None:
    state = _ensure_run_live_state(run_id=run_id, mailbox=mailbox)
    with _RUN_LIVE_LOCK:
        state["phase_reason"] = reason
        state["last_event_at"] = datetime.now(UTC)


def _maybe_set_run_ocr_quota_alert(
    *,
    run_id: UUID,
    mailbox: str,
    flags: list[str],
    attachment_id: str,
) -> None:
    """Surface the first OpenAI-quota OCR failure on the active run (live-log + progress)."""
    if classify_ocr_failure_bucket(flags) != "vision_quota_429":
        return
    state = _ensure_run_live_state(run_id=run_id, mailbox=mailbox)
    with _RUN_LIVE_LOCK:
        existing = state.get("ocr_alert")
        if isinstance(existing, dict) and str(existing.get("code") or "").startswith("openai_quota"):
            existing["count"] = int(existing.get("count") or 0) + 1
            state["last_event_at"] = datetime.now(UTC)
            return
        live = probe_openai_live_status()
        alert = build_ocr_alert(
            {"vision_quota_429": 1},
            sample_attachment_ids=[attachment_id],
            live_openai=live,
        ) or {
            "level": "critical",
            "code": "openai_quota_exhausted",
            "message": "OpenAI-Quota erschöpft — Vision-OCR blockiert; lokale OCR oder Billing prüfen",
            "count": 1,
            "sample_attachment_ids": [attachment_id],
        }
        state["ocr_blocked_reason"] = "openai_quota"
        state["ocr_alert"] = alert
        if not live.get("quota_ok"):
            state["phase_reason"] = "ocr_blocked_openai_quota"
        state["last_event_at"] = datetime.now(UTC)


def _live_finish_run(*, run_id: UUID, mailbox: str, reason: str) -> None:
    state = _ensure_run_live_state(run_id=run_id, mailbox=mailbox)
    with _RUN_LIVE_LOCK:
        state["phase_reason"] = reason
        state["currently_processing_message_id"] = None
        state["last_event_at"] = datetime.now(UTC)


def _live_mail_upsert(
    *,
    run_id: UUID,
    mailbox: str,
    message_id: str,
    subject: str | None,
    sender: str | None,
    received_at: str | None,
    mail_state: str,
    in_stage: bool | None = None,
    stage_item_id: str | None = None,
    clear_stage_item_id: bool = False,
    stage_match_reason: str | None = None,
) -> None:
    state = _ensure_run_live_state(run_id=run_id, mailbox=mailbox)
    now = datetime.now(UTC)
    with _RUN_LIVE_LOCK:
        messages = state["messages"]
        is_new = message_id not in messages
        mail_row = messages.get(message_id) or {
            "message_id": message_id,
            "subject": subject,
            "sender": sender,
            "received_at": received_at,
            "mail_state": "pending",
            "last_step_at": now,
            "list_seq": None,
            "in_stage": None,
            "stage_item_id": None,
            "stage_match_reason": None,
            "checks": [
                {
                    "name": check_name,
                    "title": LIVE_CHECK_TITLES.get(check_name, check_name),
                    "status": "pending",
                    "percent": 0,
                    "detail": None,
                }
                for check_name in LIVE_CHECK_ORDER
            ],
        }
        mail_row["subject"] = subject
        mail_row["sender"] = sender
        mail_row["received_at"] = received_at
        mail_row["mail_state"] = mail_state
        mail_row["last_step_at"] = now
        if is_new and mail_row.get("list_seq") is None:
            state["list_seq_counter"] = int(state.get("list_seq_counter") or 0) + 1
            mail_row["list_seq"] = state["list_seq_counter"]
        if in_stage is not None:
            mail_row["in_stage"] = bool(in_stage)
        if clear_stage_item_id:
            mail_row["stage_item_id"] = None
        elif stage_item_id is not None:
            mail_row["stage_item_id"] = stage_item_id
        if stage_match_reason is not None:
            mail_row["stage_match_reason"] = stage_match_reason
        messages[message_id] = mail_row
        state["last_event_at"] = now
        state["currently_processing_message_id"] = message_id
        state["messages_read"] = len(messages)
        if state.get("first_mail_latency_ms") is None and state.get("started_at"):
            state["first_mail_latency_ms"] = int((now - state["started_at"]).total_seconds() * 1000)


def _live_mail_check_update(
    *,
    run_id: UUID,
    mailbox: str,
    message_id: str,
    check_name: str,
    status: str,
    percent: int,
    detail: str | None = None,
) -> None:
    state = _ensure_run_live_state(run_id=run_id, mailbox=mailbox)
    now = datetime.now(UTC)
    with _RUN_LIVE_LOCK:
        row = state["messages"].get(message_id)
        if row is None:
            return
        checks = row.get("checks") or []
        for check in checks:
            if check.get("name") == check_name:
                check["status"] = status
                check["percent"] = max(0, min(100, int(percent)))
                check["detail"] = detail
                break
        row["last_step_at"] = now
        state["last_event_at"] = now
        state["currently_processing_message_id"] = message_id


def _stage_ready_reason_codes(
    *,
    has_attachments: bool,
    persisted_count: int,
    ocr_ready: bool,
    classification_ready: bool,
    matching_ready: bool,
    is_invoice_type: bool,
    invoice_finalize_complete: bool,
) -> list[str]:
    reasons: list[str] = []
    if has_attachments and persisted_count <= 0:
        reasons.append("no_documents")
    if not ocr_ready:
        reasons.append("ocr_not_ready")
    if not classification_ready:
        reasons.append("classification_not_ready")
    if not matching_ready:
        reasons.append("matching_not_matched")
    if is_invoice_type and not invoice_finalize_complete:
        reasons.append("invoice_finalize_incomplete")
    return reasons


def _live_mail_sync_from_item(
    db: Session,
    *,
    run_id: UUID,
    mailbox: str,
    message_id: str,
    item: MailStageItem,
    bump_last_step_at: bool = True,
) -> None:
    """Push persisted stage-item fields into the in-memory run live log for UI rows."""
    _repair_stale_item_attachment_flags(db, item=item)
    persisted_count = _attachment_row_count(db, item_id=item.id)
    display_count, has_attachments = _stage_item_attachment_display(db, item=item)
    counters = _attachment_ocr_counters(db, item_id=item.id)
    ocr_ready = persisted_count == 0 or (
        counters["total"] > 0
        and counters["done"] == counters["total"]
        and counters["failed"] == 0
    )
    classification_ready = bool(
        str(item.classification_type or "").strip()
        and _effective_doc_type_code(item.classification_type) not in {"other"}
    )
    matching_ready = str(item.matching_status or "") == "matched"
    is_invoice_type = _effective_doc_type_code(item.classification_type or "") in INVOICE_CLASSIFICATIONS
    invoice_finalize_complete = False
    if is_invoice_type:
        for att in list_stage_attachments(db, item_id=item.id):
            features = dict(att.extracted_features or {})
            cached_invoice = dict(features.get("invoice_preview_cached") or {})
            if bool(cached_invoice.get("finalize_contract_complete")):
                invoice_finalize_complete = True
                break
    is_ready = bool(
        (persisted_count > 0 or not has_attachments)
        and ocr_ready
        and classification_ready
        and matching_ready
        and (not is_invoice_type or invoice_finalize_complete)
    )
    ready_reason_codes = _stage_ready_reason_codes(
        has_attachments=has_attachments,
        persisted_count=persisted_count,
        ocr_ready=ocr_ready,
        classification_ready=classification_ready,
        matching_ready=matching_ready,
        is_invoice_type=is_invoice_type,
        invoice_finalize_complete=invoice_finalize_complete,
    )
    from app.services.matchers.email_bool import (
        build_document_matching_summary,
        build_mail_matching_preview,
        reapply_missing_prematch_contact_if_exact_email,
    )

    _reconcile_matching_blockers(item)
    attachment_names_for_repair = [
        str(att.attachment_name or "")
        for att in list_stage_attachments(db, item_id=item.id)
        if str(att.attachment_name or "").strip()
    ]
    reapply_missing_prematch_contact_if_exact_email(
        db,
        item,
        attachment_names=attachment_names_for_repair,
    )
    db.add(item)
    db.flush()
    mail_matching_preview = build_mail_matching_preview(db, item=item)
    attachments = list_stage_attachments(db, item_id=item.id)
    doc_summary = build_document_matching_summary(
        db,
        item=item,
        attachments=attachments,
    )
    doc_summary["percent"] = _document_fill_percent_from_attachments(
        db,
        item=item,
        attachments=attachments,
    )
    document_matching_summary = doc_summary
    invoice_fillable_count = 0
    invoice_fillable_total = len(INVOICE_PREFILL_FIELDS)
    for att in attachments:
        features = dict(att.extracted_features or {})
        filled, total = _invoice_fillable_counts_from_features(features)
        invoice_fillable_count = max(invoice_fillable_count, filled)
        invoice_fillable_total = max(invoice_fillable_total, total)
    for gap in list(mail_matching_preview.get("match_gaps") or []) + list(
        document_matching_summary.get("match_gaps") or []
    ):
        code = str(gap)
        if code not in ready_reason_codes:
            ready_reason_codes.append(code)
    target_table = _classification_storage_table(db, item.classification_type)
    label_de = _document_type_label_de(db, code=item.classification_type)
    storage_status, storage_label = _storage_concept_status(_effective_doc_type_code(item.classification_type))
    state = _ensure_run_live_state(run_id=run_id, mailbox=mailbox)
    now = datetime.now(UTC)
    with _RUN_LIVE_LOCK:
        row = state["messages"].get(message_id)
        if row is None:
            return
        row["stage_item_id"] = str(item.id)
        row["in_stage"] = True
        row["sender_email"] = item.sender_email
        row["sender_name"] = item.sender_name
        row["subject"] = item.subject
        # received_at is a String(64) column (see MailStageItem); never call
        # .isoformat() on it. Older code assumed datetime and crashed the whole
        # mail with `'str' object has no attribute 'isoformat'`, marking every
        # check as failed even though attachments and classification were fine.
        if item.received_at:
            received_value = item.received_at
            if hasattr(received_value, "isoformat"):
                row["received_at"] = received_value.isoformat()
            else:
                row["received_at"] = str(received_value)
        else:
            row["received_at"] = row.get("received_at")
        row["body_preview"] = item.body_preview
        row["body_text"] = item.body_text
        row["body_html"] = item.body_html
        row["body_content_type"] = item.body_content_type
        row["classification_type"] = item.classification_type
        row["classification_label_de"] = label_de
        row["classification_target_table"] = target_table
        row["storage_concept_status"] = storage_status
        row["storage_concept_label"] = storage_label
        row["entity_kind"] = item.entity_kind
        row["prematch_label"] = item.prematch_label
        row["prematch_entity_id"] = item.prematch_entity_id
        row["matching_status"] = item.matching_status
        row["matching_quality"] = item.matching_quality
        row["matching_score"] = item.matching_score
        row["prematch_confidence"] = item.prematch_confidence
        row["prematch_reason"] = item.prematch_reason
        row["attachment_count"] = int(display_count)
        row["has_attachments"] = bool(has_attachments)
        row["ocr_ready"] = bool(ocr_ready)
        row["is_ready_for_stage_list"] = bool(is_ready)
        row["stage_ready_reason_codes"] = ready_reason_codes
        row["mail_matching_preview"] = mail_matching_preview
        row["document_matching_summary"] = document_matching_summary
        row["invoice_fillable_count"] = invoice_fillable_count
        row["invoice_fillable_total"] = invoice_fillable_total
        row["invoice_duplicate_preview"] = _extract_row_invoice_duplicate_preview(item, attachments)
        row["stage_processing_status"] = (
            "ready_for_commit"
            if is_ready
            else ("processing" if not ocr_ready else "needs_review")
        )
        row["processing_state"] = item.processing_state
        row["source_folder_id"] = item.source_folder_id
        row["source_folder_name"] = item.source_folder_name
        row["source_folder_path"] = item.source_folder_path
        row["direction"] = _stage_item_direction(item)
        row["matching_reasons"] = _enrich_matching_reasons_for_display(
            db,
            item=item,
            mail_preview=mail_matching_preview,
            attachments=attachments,
        )
        _att_fnames = [a.attachment_name for a in attachments if getattr(a, "attachment_name", None)]
        _att_doc_text = "\n".join(
            _t for a in attachments
            for _t in [
                (str(a.ocr_text).strip() if a.ocr_text else ""),
                ((a.extracted_features or {}).get("invoices_text_original") or "").strip(),
            ]
            if _t
        ) or None
        row["iasp_related"] = _detect_iasp_related(
            item.subject, item.body_text or item.body_preview,
            attachment_filenames=_att_fnames,
            document_text=_att_doc_text,
        )
        row["iasp_mandant_invoice"] = row["iasp_related"] and _detect_iasp_mandant_invoice(
            item.subject, item.body_text or item.body_preview,
            document_text=_att_doc_text,
        )
        if bump_last_step_at:
            row["last_step_at"] = now
        state["last_event_at"] = now


def _resolve_stage_item_for_ingest(
    db: Session,
    *,
    mailbox: str,
    message_id: str,
) -> MailStageItem | None:
    existing = db.execute(
        select(MailStageItem)
        .where(
            MailStageItem.mailbox == mailbox,
            MailStageItem.message_id == message_id,
            MailStageItem.deleted_at.is_(None),
        )
        .order_by(MailStageItem.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    ghost = db.execute(
        select(MailStageItem.id)
        .where(
            MailStageItem.mailbox == mailbox,
            MailStageItem.message_id == message_id,
            MailStageItem.deleted_at.is_not(None),
        )
        .limit(1)
    ).scalar_one_or_none()
    if ghost is not None:
        ghost_id = ghost[0]
        db.execute(
            delete(MailStageAttachment).where(
                MailStageAttachment.mail_stage_item_id == ghost_id,
            )
        )
        db.execute(delete(MailStageItem).where(MailStageItem.id == ghost_id))
        db.flush()
    return None


def _format_supplier_display_label(s: Supplier) -> str:
    company = str(s.company or "").strip()
    if company:
        return company
    person = f"{s.first_name or ''} {s.name or ''}".strip()
    return person or str(s.name or "").strip() or str(s.id)


def _format_customer_display_label(c: Customer) -> str:
    return str(c.company_name or "").strip() or str(c.id)


def _cleanup_mail_to_classify_on_commit(db: Session, *, mailbox: str, message_id: str) -> None:
    if not mailbox or not message_id:
        return
    db.execute(
        delete(MailToClassify).where(
            MailToClassify.mailbox == mailbox,
            MailToClassify.message_id_o365 == message_id,
        )
    )


_COMMITTED_EMAIL_STATES = ("committed", "matched_confirmed")


def _is_mail_committed(db: Session, *, mailbox: str, message_id: str) -> bool:
    if not str(mailbox or "").strip() or not str(message_id or "").strip():
        return False
    row = db.execute(
        select(DocumentsEmail.id).where(
            DocumentsEmail.mailbox == mailbox,
            DocumentsEmail.message_id_o365 == message_id,
            DocumentsEmail.deleted_at.is_(None),
            DocumentsEmail.processing_state.in_(_COMMITTED_EMAIL_STATES),
        ).limit(1)
    ).scalar_one_or_none()
    return row is not None


def _count_committed_documents_emails(db: Session, *, mailbox: str) -> int:
    return int(
        db.execute(
            select(func.count(DocumentsEmail.id)).where(
                DocumentsEmail.mailbox == mailbox,
                DocumentsEmail.deleted_at.is_(None),
                DocumentsEmail.processing_state.in_(_COMMITTED_EMAIL_STATES),
            )
        ).scalar_one()
        or 0
    )


def _active_staging_queue_row_ids(db: Session, *, mailbox: str) -> set[UUID]:
    """Queue rows actively ingesting (status=staging + stage_item on a running run)."""
    running_run_ids = db.execute(
        select(MailStageRun.id).where(
            MailStageRun.mailbox == mailbox,
            MailStageRun.status == "running",
            MailStageRun.deleted_at.is_(None),
        )
    ).scalars().all()
    if not running_run_ids:
        return set()
    rows = db.execute(
        select(MailToClassify.id)
        .join(MailStageItem, MailToClassify.stage_item_id == MailStageItem.id)
        .where(
            MailToClassify.mailbox == mailbox,
            MailToClassify.status == "staging",
            MailToClassify.stage_item_id.is_not(None),
            MailStageItem.deleted_at.is_(None),
            MailStageItem.run_id.in_(running_run_ids),
        )
    ).scalars().all()
    return {row for row in rows}


def _reset_orphaned_staging_queue_rows(
    db: Session,
    *,
    mailbox: str,
    max_age_minutes: int = 15,
) -> int:
    """Reset queue rows stuck in staging after crash/restart (never delete)."""
    del db
    cutoff = datetime.now(UTC) - timedelta(minutes=max(1, int(max_age_minutes)))
    read_session = SessionLocal()
    try:
        active_ids = _active_staging_queue_row_ids(read_session, mailbox=mailbox)
        rows = read_session.execute(
            select(MailToClassify.id, MailToClassify.updated_at).where(
                MailToClassify.mailbox == mailbox,
                MailToClassify.status == "staging",
            )
        ).all()
    finally:
        read_session.close()

    reset_ids: list[UUID] = []
    for row_id, updated_at in rows:
        if row_id in active_ids:
            continue
        if updated_at is not None and updated_at.tzinfo is None:
            updated_at = updated_at.replace(tzinfo=UTC)
        if updated_at is not None and updated_at >= cutoff:
            continue
        reset_ids.append(row_id)
    if not reset_ids:
        return 0

    write_session = SessionLocal()
    try:
        write_session.execute(text("SET LOCAL lock_timeout = '2s'"))
        result = write_session.execute(
            text(
                """
                UPDATE mail_to_classify AS q
                SET status = 'pending',
                    last_error = NULL,
                    updated_at = NOW()
                FROM (
                    SELECT id
                    FROM mail_to_classify
                    WHERE mailbox = :mailbox
                      AND status = 'staging'
                      AND id = ANY(CAST(:ids AS uuid[]))
                    FOR UPDATE SKIP LOCKED
                ) AS locked
                WHERE q.id = locked.id
                """
            ),
            {"mailbox": mailbox, "ids": reset_ids},
        )
        write_session.commit()
        reset_count = int(result.rowcount or 0)
    except Exception:
        write_session.rollback()
        return 0
    finally:
        write_session.close()

    if reset_count:
        logger.info(
            "queue-staging-recovery: reset %s orphaned staging rows mailbox=%s",
            reset_count,
            mailbox,
        )
    return reset_count


def _reconcile_queue_against_documents_emails(
    db: Session,
    *,
    mailbox: str,
    apply: bool = False,
) -> dict[str, Any]:
    """Reverse pass: align mail_to_classify with documents_emails committed SoT."""
    active_staging_ids = _active_staging_queue_row_ids(db, mailbox=mailbox)
    queue_rows = db.execute(
        select(MailToClassify).where(MailToClassify.mailbox == mailbox)
    ).scalars().all()
    stats: dict[str, Any] = {
        "queue_committed_removed": 0,
        "queue_reset_to_pending": 0,
        "queue_already_pending": 0,
        "queue_staging_preserved": 0,
    }
    reset_statuses = {"staged", "staging", "committed", "skipped", "error"}

    for queue_row in queue_rows:
        message_id = str(queue_row.message_id_o365 or "").strip()
        if not message_id:
            continue
        if _is_mail_committed(db, mailbox=mailbox, message_id=message_id):
            if apply:
                db.delete(queue_row)
            stats["queue_committed_removed"] = int(stats["queue_committed_removed"]) + 1
            continue
        if str(queue_row.status or "") == "pending":
            stats["queue_already_pending"] = int(stats["queue_already_pending"]) + 1
            continue
        if queue_row.id in active_staging_ids and str(queue_row.status or "") == "staging":
            stats["queue_staging_preserved"] = int(stats["queue_staging_preserved"]) + 1
            continue
        if str(queue_row.status or "") in reset_statuses:
            if apply:
                prior_status = str(queue_row.status or "")
                queue_row.status = "pending"
                queue_row.last_error = None
                if prior_status != "staging":
                    queue_row.stage_item_id = None
            stats["queue_reset_to_pending"] = int(stats["queue_reset_to_pending"]) + 1

    if apply:
        db.flush()
    remaining_committed_in_queue = 0
    for queue_row in db.execute(select(MailToClassify).where(MailToClassify.mailbox == mailbox)).scalars().all():
        message_id = str(queue_row.message_id_o365 or "").strip()
        if message_id and _is_mail_committed(db, mailbox=mailbox, message_id=message_id):
            remaining_committed_in_queue += 1
    stats["reconciliation_ok"] = remaining_committed_in_queue == 0
    return stats


def build_queue_stats(db: Session, *, mailbox: str) -> dict[str, Any]:
    rows = db.execute(
        select(MailToClassify.status, func.count(MailToClassify.id))
        .where(MailToClassify.mailbox == mailbox)
        .group_by(MailToClassify.status)
    ).all()
    counts = {str(status or "unknown"): int(count or 0) for status, count in rows}
    pending = int(counts.get("pending", 0))
    staging = int(counts.get("staging", 0))
    staged = int(counts.get("staged", 0))
    error = int(counts.get("error", 0))
    return {
        "mailbox": mailbox,
        "pending": pending,
        "staging": staging,
        "staged": staged,
        "error": error,
        "total": pending + staging + staged + error + int(counts.get("skipped", 0)) + int(counts.get("committed", 0)),
    }


def build_queue_graph_reconciliation(db: Session, *, mailbox: str) -> dict[str, Any]:
    stats = build_queue_stats(db, mailbox=mailbox)
    committed_count = db.execute(
        select(func.count(DocumentsEmail.id)).where(
            DocumentsEmail.mailbox == mailbox,
            DocumentsEmail.deleted_at.is_(None),
            DocumentsEmail.processing_state.in_(_COMMITTED_EMAIL_STATES),
        )
    ).scalar_one()
    gap_reasons: list[str] = []
    if stats["pending"] + stats["staged"] + stats["error"] > 0:
        gap_reasons.append("queue_has_uncommitted_rows")
    if not gap_reasons:
        gap_reasons.append("queue_counts_only")
    return {
        "mailbox": mailbox,
        "queue_pending": stats["pending"],
        "queue_staging": stats["staging"],
        "queue_staged": stats["staged"],
        "queue_error": stats["error"],
        "queue_total_visible": stats["pending"] + stats["staging"] + stats["staged"] + stats["error"],
        "documents_emails_committed_count": int(committed_count or 0),
        "reconciliation_ok": stats["error"] == 0,
        "gap_reasons": gap_reasons,
    }


def _committed_message_ids(db: Session, *, mailbox: str) -> set[str]:
    rows = db.execute(
        select(DocumentsEmail.message_id_o365).where(
            DocumentsEmail.mailbox == mailbox,
            DocumentsEmail.deleted_at.is_(None),
            DocumentsEmail.processing_state.in_(_COMMITTED_EMAIL_STATES),
            DocumentsEmail.message_id_o365.is_not(None),
        )
    ).scalars().all()
    return {str(row).strip() for row in rows if str(row or "").strip()}


def _backfill_queue_from_stage_item(db: Session, *, queue_row: MailToClassify, item: MailStageItem) -> None:
    attachments = db.execute(
        select(MailStageAttachment).where(
            MailStageAttachment.mail_stage_item_id == item.id,
            MailStageAttachment.deleted_at.is_(None),
        )
    ).scalars().all()
    if attachments:
        queue_row.known_storage_paths = {
            str(att.id): str(att.storage_path or "")
            for att in attachments
            if str(att.storage_path or "").strip()
        }
        queue_row.known_attachment_hashes = {
            str(att.id): str(att.file_hash or "")
            for att in attachments
            if str(att.file_hash or "").strip()
        }
    queue_row.stage_item_id = item.id
    if item.processing_state == "staged":
        queue_row.status = "staged"


def purge_blocked_folder_stage_and_queue(
    db: Session,
    *,
    mailbox: str | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    """Remove Postausgang/Sent rows from mail_stage_items and mail_to_classify."""
    blocked_names = set(settings.ms_graph_mail_folder_blocklist_names)
    report: dict[str, Any] = {
        "mailbox": mailbox,
        "apply": bool(apply),
        "blocked_folders": sorted(blocked_names),
        "queue_rows_matched": 0,
        "queue_rows_removed": 0,
        "stage_items_matched": 0,
        "stage_items_removed": 0,
        "stage_files_removed": 0,
        "samples": [],
    }

    queue_stmt = select(MailToClassify)
    if mailbox:
        queue_stmt = queue_stmt.where(MailToClassify.mailbox == mailbox)
    blocked_queue_ids: set[UUID] = set()
    for row in db.execute(queue_stmt).scalars().all():
        if not _mail_folder_row_blocked(
            source_folder_path=row.source_folder_path,
            blocked_names=blocked_names,
        ):
            continue
        blocked_queue_ids.add(row.id)
        if len(report["samples"]) < 12:
            report["samples"].append(
                {
                    "kind": "queue",
                    "subject": row.subject,
                    "folder": row.source_folder_path,
                    "status": row.status,
                    "message_id": row.message_id_o365,
                }
            )

    stage_stmt = select(MailStageItem).where(MailStageItem.deleted_at.is_(None))
    if mailbox:
        stage_stmt = stage_stmt.where(MailStageItem.mailbox == mailbox)
    blocked_stage_ids: list[UUID] = []
    for item in db.execute(stage_stmt).scalars().all():
        if not _mail_folder_row_blocked(
            source_folder_path=item.source_folder_path,
            source_folder_name=item.source_folder_name,
            blocked_names=blocked_names,
        ):
            continue
        blocked_stage_ids.append(item.id)
        if len(report["samples"]) < 12:
            report["samples"].append(
                {
                    "kind": "stage",
                    "subject": item.subject,
                    "folder": item.source_folder_path or item.source_folder_name,
                    "processing_state": item.processing_state,
                    "message_id": item.message_id,
                }
            )

    report["queue_rows_matched"] = len(blocked_queue_ids)
    report["stage_items_matched"] = len(blocked_stage_ids)

    if not apply:
        return report

    stage_paths: list[Path] = []
    for item_id in blocked_stage_ids:
        stage_paths.extend(_collect_stage_attachment_paths(db, item_id=item_id))
        _hard_delete_stage_runtime_data(db, item_id=item_id)
    if stage_paths:
        _cleanup_stage_files(stage_paths)
    report["stage_files_removed"] = len(stage_paths)
    report["stage_items_removed"] = len(blocked_stage_ids)

    queue_delete_ids = set(blocked_queue_ids)
    if blocked_stage_ids:
        linked_queue_ids = db.execute(
            select(MailToClassify.id).where(MailToClassify.stage_item_id.in_(blocked_stage_ids))
        ).all()
        queue_delete_ids.update(row[0] for row in linked_queue_ids)
    if queue_delete_ids:
        deleted = db.execute(delete(MailToClassify).where(MailToClassify.id.in_(queue_delete_ids)))
        report["queue_rows_removed"] = int(deleted.rowcount or 0)

    db.commit()
    return report


def sync_mailbox_to_classify_queue(
    db: Session,
    *,
    mailbox: str,
    client: GraphMailClient,
    apply: bool = False,
    full: bool = True,
    since: datetime | None = None,
) -> dict[str, Any]:
    """Metadata-only mailbox scan; diff vs documents_emails; UPSERT mail_to_classify."""
    now = datetime.now(UTC)
    allowed_folder_ids, folder_paths = _allowed_folder_scope(client, mailbox)
    committed_ids = _committed_message_ids(db, mailbox=mailbox)
    # IASP exclude-list: never re-queue messages the user has explicitly excluded.
    iasp_excluded_ids = _iasp_excluded_message_ids()
    report: dict[str, Any] = {
        "mailbox": mailbox,
        "apply": bool(apply),
        "full": bool(full),
        "since": since.isoformat() if since else None,
        "graph_messages_seen": 0,
        "committed_skipped": 0,
        "iasp_excluded_skipped": 0,
        "pending_upserted": 0,
        "pending_updated": 0,
        "queue_removed_committed": 0,
        "queue_stale_staged_fixed": 0,
        "stage_reuse_backfilled": 0,
        "documents_emails_committed_count": _count_committed_documents_emails(db, mailbox=mailbox),
        "errors": [],
    }

    for folder_id in allowed_folder_ids:
        folder_path = folder_paths.get(folder_id) or folder_id
        next_link: str | None = None
        while True:
            page = client.list_folder_messages_page(
                mailbox,
                folder_id=folder_id,
                top=50,
                next_link=next_link,
            )
            for msg in page.messages or []:
                report["graph_messages_seen"] = int(report["graph_messages_seen"]) + 1
                msg_id = str(msg.id or "").strip()
                if not msg_id:
                    continue
                msg_received = _parse_received(msg.received_at)
                if since and msg_received and msg_received <= since:
                    continue
                if msg_id in committed_ids:
                    report["committed_skipped"] = int(report["committed_skipped"]) + 1
                    if apply:
                        deleted = db.execute(
                            delete(MailToClassify).where(
                                MailToClassify.mailbox == mailbox,
                                MailToClassify.message_id_o365 == msg_id,
                            )
                        )
                        if deleted.rowcount:
                            report["queue_removed_committed"] = int(report["queue_removed_committed"]) + int(deleted.rowcount or 0)
                    continue

                # IASP exclude: remove from queue and never re-queue.
                if msg_id in iasp_excluded_ids:
                    report["iasp_excluded_skipped"] = int(report["iasp_excluded_skipped"]) + 1
                    if apply:
                        db.execute(
                            delete(MailToClassify).where(
                                MailToClassify.mailbox == mailbox,
                                MailToClassify.message_id_o365 == msg_id,
                            )
                        )
                    continue

                existing_queue = db.execute(
                    select(MailToClassify).where(
                        MailToClassify.mailbox == mailbox,
                        MailToClassify.message_id_o365 == msg_id,
                    )
                ).scalar_one_or_none()

                stage_item = db.execute(
                    select(MailStageItem)
                    .where(
                        MailStageItem.mailbox == mailbox,
                        MailStageItem.message_id == msg_id,
                        MailStageItem.deleted_at.is_(None),
                    )
                    .order_by(MailStageItem.created_at.desc())
                    .limit(1)
                ).scalar_one_or_none()

                if not apply:
                    if existing_queue is None:
                        report["pending_upserted"] = int(report["pending_upserted"]) + 1
                    else:
                        report["pending_updated"] = int(report["pending_updated"]) + 1
                    if stage_item is not None:
                        report["stage_reuse_backfilled"] = int(report["stage_reuse_backfilled"]) + 1
                    continue

                if existing_queue is None:
                    queue_row = MailToClassify(
                        mailbox=mailbox,
                        message_id_o365=msg_id,
                        internet_message_id=msg.internet_message_id,
                        subject=msg.subject,
                        sender_email=msg.sender_email,
                        sender_name=msg.sender_name,
                        received_at=msg_received,
                        has_attachments=bool(msg.has_attachments),
                        source_folder_id=folder_id,
                        source_folder_path=folder_path,
                        direction="sent" if "sent" in folder_path.lower() or "gesendet" in folder_path.lower() else "received",
                        status="pending",
                        last_mailbox_scan_at=now,
                    )
                    db.add(queue_row)
                    report["pending_upserted"] = int(report["pending_upserted"]) + 1
                else:
                    queue_row = existing_queue
                    prior_status = str(queue_row.status or "")
                    if prior_status in {"committed", "skipped", "staged", "error"}:
                        queue_row.status = "pending"
                        if prior_status == "staged":
                            report["queue_stale_staged_fixed"] = int(report["queue_stale_staged_fixed"]) + 1
                    queue_row.internet_message_id = msg.internet_message_id
                    queue_row.subject = msg.subject
                    queue_row.sender_email = msg.sender_email
                    queue_row.sender_name = msg.sender_name
                    queue_row.received_at = msg_received
                    queue_row.has_attachments = bool(msg.has_attachments)
                    queue_row.source_folder_id = folder_id
                    queue_row.source_folder_path = folder_path
                    queue_row.direction = (
                        "sent" if "sent" in folder_path.lower() or "gesendet" in folder_path.lower() else "received"
                    )
                    queue_row.last_mailbox_scan_at = now
                    queue_row.last_error = None
                    report["pending_updated"] = int(report["pending_updated"]) + 1

                if stage_item is not None:
                    _backfill_queue_from_stage_item(db, queue_row=queue_row, item=stage_item)
                    report["stage_reuse_backfilled"] = int(report["stage_reuse_backfilled"]) + 1
                    if not _is_mail_committed(db, mailbox=mailbox, message_id=msg_id):
                        queue_row.status = "pending"

            next_link = page.next_link
            if not next_link:
                break

    reverse_stats = _reconcile_queue_against_documents_emails(db, mailbox=mailbox, apply=apply)
    report.update(reverse_stats)
    report["documents_emails_committed_count"] = _count_committed_documents_emails(db, mailbox=mailbox)

    if apply:
        db.commit()
    return report


def _finalize_stage_run_after_ingest(db: Session, *, run_id: UUID) -> MailStageRun:
    run = get_stage_run(db, run_id)
    barrier_round = 0
    max_barrier_rounds = 240
    no_progress_rounds = 0
    last_pending_for_run: int | None = None
    while barrier_round < max_barrier_rounds:
        barrier_round += 1
        pending_for_run = int(
            db.execute(
                select(func.count(MailStageAttachment.id))
                .join(MailStageItem, MailStageAttachment.mail_stage_item_id == MailStageItem.id)
                .where(
                    MailStageItem.run_id == run.id,
                    MailStageItem.deleted_at.is_(None),
                    MailStageAttachment.deleted_at.is_(None),
                    MailStageAttachment.ocr_status.in_(["queued", "processing", "failed"]),
                )
            ).scalar_one()
            or 0
        )
        if pending_for_run <= 0:
            staged_run_items = db.execute(
                select(MailStageItem)
                .where(
                    MailStageItem.run_id == run.id,
                    MailStageItem.deleted_at.is_(None),
                    MailStageItem.processing_state == "staged",
                )
                .order_by(MailStageItem.created_at.asc())
            ).scalars().all()
            for stage_item in staged_run_items:
                _recompute_item_matching(db, stage_item)
            db.commit()
            break
        stats = process_pending_attachment_enrichment(
            db,
            mailbox=run.mailbox,
            run_id=run.id,
            limit=200,
            slow_limit=50,
        )
        staged_run_items = db.execute(
            select(MailStageItem)
            .where(
                MailStageItem.run_id == run.id,
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "staged",
            )
            .order_by(MailStageItem.created_at.asc())
        ).scalars().all()
        for stage_item in staged_run_items:
            _recompute_item_matching(db, stage_item)
        processed_now = int((stats or {}).get("processed") or 0)
        failed_now = int((stats or {}).get("failed") or 0)
        if last_pending_for_run is not None and pending_for_run >= last_pending_for_run and processed_now == 0 and failed_now == 0:
            no_progress_rounds += 1
        else:
            no_progress_rounds = 0
        last_pending_for_run = pending_for_run
        db.commit()
        if no_progress_rounds >= 20:
            logger.warning(
                "mail-stage completion barrier stopped with pending rows run_id=%s pending=%s rounds=%s",
                str(run.id),
                int(pending_for_run),
                int(barrier_round),
            )
            break
    try:
        run_bulk_reclassification(db, limit=1000, only_staged=True, full_scan=True)
    except ValueError:
        staged_run_items = db.execute(
            select(MailStageItem)
            .where(
                MailStageItem.run_id == run.id,
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "staged",
            )
            .order_by(MailStageItem.created_at.asc())
        ).scalars().all()
        for stage_item in staged_run_items:
            _recompute_item_matching(db, stage_item)
    db.commit()
    run = get_stage_run(db, run_id)
    run.status = "done"
    run.finished_at = datetime.now(UTC)
    run.next_link = None
    mailbox_state = get_or_create_mailbox_state(db, mailbox=run.mailbox)
    if run.last_message_received_at:
        previous_dt = _parse_received(mailbox_state.last_seen_received_at)
        current_dt = _parse_received(run.last_message_received_at)
        if current_dt and (not previous_dt or current_dt > previous_dt):
            mailbox_state.last_seen_received_at = run.last_message_received_at
    mailbox_state.last_run_finished_at = datetime.now(UTC)
    mailbox_state.last_run_status = "done"
    mailbox_state.last_run_error = None
    if mailbox_state.cron_enabled:
        mailbox_state.next_run_at = datetime.now(UTC) + timedelta(minutes=max(1, mailbox_state.cron_interval_minutes))
    db.commit()
    db.refresh(run)
    _live_finish_run(run_id=run.id, mailbox=run.mailbox, reason="done")
    return run


def _run_stage_ingestion_from_queue(db: Session, *, run_id: UUID, top: int) -> MailStageRun:
    max_messages = max(1, min(int(top), 50))
    run = get_stage_run(db, run_id)
    _reset_orphaned_staging_queue_rows(db, mailbox=run.mailbox)
    db.commit()
    client = GraphMailClient()
    _live_phase_reason(run_id=run.id, mailbox=run.mailbox, reason="queue_ingest_start")
    pending_rows = db.execute(
        select(MailToClassify)
        .where(
            MailToClassify.mailbox == run.mailbox,
            MailToClassify.status == "pending",
        )
        .order_by(MailToClassify.received_at.desc().nullslast(), MailToClassify.created_at.desc())
        .limit(max_messages)
    ).scalars().all()

    try:
        for queue_row in pending_rows:
            run = get_stage_run(db, run_id)
            if run.status in {"paused", "cancelled"}:
                _live_finish_run(run_id=run.id, mailbox=run.mailbox, reason=f"run_{run.status}")
                return run

            message_id = str(queue_row.message_id_o365 or "").strip()
            if not message_id:
                continue

            _qfp = queue_row.source_folder_path or ""
            if _mail_folder_row_blocked(
                source_folder_path=_qfp,
                source_folder_name=_qfp.rsplit("/", 1)[-1] if _qfp else None,
            ):
                db.execute(delete(MailToClassify).where(MailToClassify.id == queue_row.id))
                db.commit()
                continue

            queue_row.status = "staging"
            queue_row.last_error = None
            db.commit()

            if _is_mail_committed(db, mailbox=run.mailbox, message_id=message_id):
                db.execute(
                    delete(MailToClassify).where(MailToClassify.id == queue_row.id)
                )
                db.commit()
                _live_mail_upsert(
                    run_id=run.id,
                    mailbox=run.mailbox,
                    message_id=message_id,
                    subject=queue_row.subject,
                    sender=queue_row.sender_email or queue_row.sender_name,
                    received_at=queue_row.received_at.isoformat() if queue_row.received_at else None,
                    mail_state="already_committed",
                    in_stage=False,
                    clear_stage_item_id=True,
                    stage_match_reason="documents_email_committed",
                )
                continue

            # IASP exclude: discard queue row without staging.
            if _is_iasp_excluded(message_id):
                db.execute(
                    delete(MailToClassify).where(MailToClassify.id == queue_row.id)
                )
                db.commit()
                continue

            run.total_messages_seen += 1
            if queue_row.has_attachments:
                run.total_messages_with_attachments += 1
            if queue_row.received_at:
                run.last_message_received_at = queue_row.received_at.isoformat()

            _live_mail_upsert(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=message_id,
                subject=queue_row.subject,
                sender=queue_row.sender_email or queue_row.sender_name,
                received_at=run.last_message_received_at,
                mail_state="email_read",
            )

            try:
                msg = client.get_message(run.mailbox, message_id)
            except Exception as exc:  # noqa: BLE001
                queue_row.status = "error"
                queue_row.last_error = str(exc)[:2000]
                run.total_failed += 1
                db.commit()
                continue

            # --- IASP pre-ingest auto-exclude ---
            _att_fnames = [a.name for a in (msg.attachments or []) if getattr(a, "name", None)]
            _pre_body = msg.body_text or queue_row.body_preview
            if _detect_iasp_related(
                queue_row.subject,
                _pre_body,
                attachment_filenames=_att_fnames,
            ) and not _detect_iasp_mandant_invoice(
                queue_row.subject,
                _pre_body,
            ):
                _iasp_add_exclusion(
                    mailbox=run.mailbox,
                    message_id_o365=message_id,
                    subject=queue_row.subject,
                    sender_email=queue_row.sender_email,
                    reason="auto_iasp_detect_ingest",
                )
                db.execute(delete(MailToClassify).where(MailToClassify.id == queue_row.id))
                db.commit()
                continue

            folder_id = str(queue_row.source_folder_id or msg.parent_folder_id or "")
            folder_path = str(queue_row.source_folder_path or folder_id)
            _ingest_single_mail_into_stage(
                db,
                run_id=run_id,
                client=client,
                msg=msg,
                folder_id=folder_id,
                folder_path=folder_path,
                queue_row=queue_row,
            )
            db.commit()

            _post_item = db.execute(
                select(MailStageItem).where(
                    MailStageItem.message_id == message_id,
                    MailStageItem.mailbox == run.mailbox,
                    MailStageItem.deleted_at.is_(None),
                )
            ).scalar_one_or_none()
            if _post_item is not None:
                _post_atts = list_stage_attachments(db, item_id=_post_item.id)
                _doc_blob = _normalize_iasp_blob("\n".join(
                    _t for a in _post_atts
                    for _t in [
                        (str(a.ocr_text).strip() if a.ocr_text else ""),
                        ((a.extracted_features or {}).get("invoices_text_original") or "").strip(),
                    ]
                    if _t
                ))
                _is_mandant_inv = _doc_blob and _detect_iasp_mandant_invoice(
                    _post_item.subject, _post_item.body_text,
                    document_text=_doc_blob,
                )
                if _doc_blob and not _is_mandant_inv and any(tok in _doc_blob for tok in _IASP_SAFE_DOC_TOKENS_MODULE):
                    logger.info(
                        "Post-ingest IASP detected in OCR text for message_id=%s item=%s — auto-excluding",
                        message_id, _post_item.id,
                    )
                    _iasp_add_exclusion(
                        mailbox=run.mailbox,
                        message_id_o365=message_id,
                        subject=_post_item.subject,
                        sender_email=_post_item.sender_email,
                        reason="auto_iasp_postingest_ocr",
                    )
                    _hard_delete_stage_runtime_data(db, item_id=_post_item.id)
                    db.commit()

        return _finalize_stage_run_after_ingest(db, run_id=run_id)
    except Exception as exc:  # noqa: BLE001
        run = get_stage_run(db, run_id)
        run.status = "failed"
        run.last_error = str(exc)[:2000]
        run.finished_at = datetime.now(UTC)
        mailbox_state = get_or_create_mailbox_state(db, mailbox=run.mailbox)
        mailbox_state.last_run_finished_at = datetime.now(UTC)
        mailbox_state.last_run_status = "failed"
        mailbox_state.last_run_error = str(exc)[:2000]
        db.commit()
        db.refresh(run)
        _live_finish_run(run_id=run.id, mailbox=run.mailbox, reason="failed")
        return run


def create_stage_run(db: Session, *, mailbox: str, mode: str = "queue") -> MailStageRun:
    run = MailStageRun(mailbox=mailbox, status="queued", mode=mode)
    db.add(run)
    db.commit()
    db.refresh(run)
    _ensure_run_live_state(run_id=run.id, mailbox=mailbox, started_at=run.created_at)
    return run


def reset_staged_items_for_mailbox(db: Session, *, mailbox: str) -> int:
    staged_rows = db.execute(
        select(MailStageItem.id).where(
            MailStageItem.mailbox == mailbox,
            MailStageItem.deleted_at.is_(None),
            MailStageItem.processing_state == "staged",
        )
    ).all()
    staged_ids = [row[0] for row in staged_rows]
    if staged_ids:
        db.execute(
            delete(MailStageAttachment).where(
                MailStageAttachment.mail_stage_item_id.in_(staged_ids),
            )
        )
        db.execute(
            delete(MailStageItem).where(
                MailStageItem.id.in_(staged_ids),
            )
        )
    # Clean up historical soft-deleted rows as well, they block new inserts
    # due uq_mail_stage_items_mailbox_message.
    soft_deleted_rows = db.execute(
        select(MailStageItem.id).where(
            MailStageItem.mailbox == mailbox,
            MailStageItem.deleted_at.is_not(None),
        )
    ).all()
    soft_deleted_ids = [row[0] for row in soft_deleted_rows]
    if soft_deleted_ids:
        db.execute(
            delete(MailStageAttachment).where(
                MailStageAttachment.mail_stage_item_id.in_(soft_deleted_ids),
            )
        )
        db.execute(
            delete(MailStageItem).where(
                MailStageItem.id.in_(soft_deleted_ids),
            )
        )
    db.commit()
    return len(staged_ids)


def get_stage_run(db: Session, run_id: UUID) -> MailStageRun:
    run = db.get(MailStageRun, run_id)
    if not run or run.deleted_at is not None:
        raise ValueError("Stage run not found")
    return run


def _run_stale_info(run: MailStageRun, *, stale_after_seconds: int) -> tuple[bool, int]:
    if run.status != "running":
        return False, 0
    now = datetime.now(UTC)
    ref = run.updated_at or run.started_at or run.created_at
    if ref is None:
        return False, 0
    age_seconds = int(max(0.0, (now - ref).total_seconds()))
    return age_seconds >= max(30, int(stale_after_seconds)), age_seconds


def list_running_runs(
    db: Session,
    *,
    mailbox: str | None = None,
) -> list[MailStageRun]:
    stmt = select(MailStageRun).where(
        MailStageRun.deleted_at.is_(None),
        MailStageRun.status == "running",
    )
    if mailbox:
        stmt = stmt.where(MailStageRun.mailbox == mailbox)
    return db.execute(stmt.order_by(MailStageRun.created_at.asc())).scalars().all()


def get_latest_running_run(
    db: Session,
    *,
    mailbox: str | None = None,
) -> MailStageRun | None:
    rows = list_running_runs(db, mailbox=mailbox)
    if not rows:
        return None
    return rows[-1]


def cancel_running_runs(
    db: Session,
    *,
    mailbox: str | None = None,
    stale_only: bool = True,
    stale_after_seconds: int = RUN_STALE_AFTER_SECONDS_DEFAULT,
    reason: str = "stale_no_progress",
) -> dict[str, Any]:
    rows = list_running_runs(db, mailbox=mailbox)
    cancelled: list[str] = []
    for run in rows:
        is_stale, _ = _run_stale_info(run, stale_after_seconds=stale_after_seconds)
        if stale_only and not is_stale:
            continue
        if _force_cancel_run_row(run.id, reason=reason, mailbox=str(run.mailbox or "")):
            cancelled.append(str(run.id))
    if cancelled and mailbox:
        _force_reset_staging_for_mailbox(mailbox=mailbox)
    return {
        "ok": True,
        "stale_only": stale_only,
        "running_before": len(rows),
        "cancelled": len(cancelled),
        "cancelled_run_ids": cancelled,
    }


def _force_cancel_run_row(run_id: UUID, *, reason: str, mailbox: str = "") -> bool:
    """Cancel one run row on a fresh DB session so ingest locks cannot block API requests."""
    session = SessionLocal()
    try:
        session.execute(text("SET LOCAL lock_timeout = '3s'"))
        result = session.execute(
            text(
                """
                UPDATE mail_stage_runs
                SET status = 'cancelled',
                    finished_at = NOW(),
                    last_error = :reason,
                    updated_at = NOW()
                WHERE id = :run_id
                  AND status IN ('running', 'queued', 'paused')
                """
            ),
            {"run_id": str(run_id), "reason": str(reason or "cancelled")[:2000]},
        )
        session.commit()
        if int(result.rowcount or 0) > 0:
            resolved_mailbox = str(mailbox or "").strip() or str(
                session.execute(
                    select(MailStageRun.mailbox).where(MailStageRun.id == run_id).limit(1)
                ).scalar_one_or_none()
                or ""
            )
            _live_finish_run(run_id=run_id, mailbox=resolved_mailbox, reason="cancelled")
            return True
        return False
    except Exception:
        session.rollback()
        return False
    finally:
        session.close()


def _force_reset_staging_for_mailbox(*, mailbox: str) -> int:
    """Reset staging queue rows without blocking on ingest row locks."""
    session = SessionLocal()
    try:
        session.execute(text("SET LOCAL lock_timeout = '2s'"))
        result = session.execute(
            text(
                """
                UPDATE mail_to_classify AS q
                SET status = 'pending',
                    last_error = NULL,
                    updated_at = NOW()
                FROM (
                    SELECT id
                    FROM mail_to_classify
                    WHERE mailbox = :mailbox
                      AND status = 'staging'
                    FOR UPDATE SKIP LOCKED
                ) AS locked
                WHERE q.id = locked.id
                """
            ),
            {"mailbox": mailbox},
        )
        session.commit()
        return int(result.rowcount or 0)
    except Exception:
        session.rollback()
        return 0
    finally:
        session.close()


def _reset_staging_for_mailbox(db: Session, *, mailbox: str) -> int:
    del db
    return _force_reset_staging_for_mailbox(mailbox=mailbox)


def _run_cancel_requested(db: Session, *, run_id: UUID) -> bool:
    status = db.execute(
        select(MailStageRun.status).where(MailStageRun.id == run_id).limit(1)
    ).scalar_one_or_none()
    return str(status or "") in {"paused", "cancelled"}


def build_run_live_log(*, run_id: UUID) -> dict[str, Any]:
    key = str(run_id)
    with _RUN_LIVE_LOCK:
        state = _RUN_LIVE_LOG.get(key)
        if state is None:
            return {
                "run_id": run_id,
                "mailbox": "",
                "started_at": None,
                "last_event_at": None,
                "elapsed_ms": 0,
                "first_mail_latency_ms": None,
                "mails_read": 0,
                "mails_per_second": 0.0,
                "currently_processing_message_id": None,
                "phase_reason": None,
                "items": [],
            }
        items = list(state["messages"].values())
        current_msg_id = state.get("currently_processing_message_id")
        def _list_sort_key(row: dict[str, Any]) -> tuple[int, int, str]:
            list_seq = row.get("list_seq")
            if list_seq is not None:
                return (0, int(list_seq), str(row.get("message_id") or ""))
            if row.get("received_at"):
                try:
                    received_ts = int(
                        datetime.fromisoformat(str(row["received_at"]).replace("Z", "+00:00")).timestamp()
                    )
                    return (1, received_ts, str(row.get("message_id") or ""))
                except (TypeError, ValueError):
                    pass
            # Never sort by last_step_at — it changes on checks/matching and reshuffles the UI.
            return (2, 0, str(row.get("message_id") or ""))

        items.sort(key=_list_sort_key)
        if len(items) > 50:
            items = items[-50:]
        start = state.get("started_at")
        last_event = state.get("last_event_at")
        elapsed_ms = int((last_event - start).total_seconds() * 1000) if start and last_event else 0
        mails_read = int(state.get("messages_read") or 0)
        mails_per_second = round((mails_read / max(1.0, elapsed_ms / 1000.0)), 3) if elapsed_ms > 0 else 0.0
        out_items: list[dict[str, Any]] = []
        for row in items:
            checks = row.get("checks") or []
            checks_done = sum(1 for c in checks if c.get("status") == "done")
            checks_total = len(checks)
            matching_percent = int((checks_done / checks_total) * 100) if checks_total else 0
            out_items.append(
                {
                    "message_id": row.get("message_id"),
                    "subject": row.get("subject"),
                    "sender": row.get("sender"),
                    "sender_email": row.get("sender_email"),
                    "sender_name": row.get("sender_name"),
                    "received_at": row.get("received_at"),
                    "mail_state": row.get("mail_state") or "pending",
                    "last_step_at": row.get("last_step_at"),
                    "in_stage": row.get("in_stage"),
                    "stage_item_id": row.get("stage_item_id"),
                    "stage_match_reason": row.get("stage_match_reason"),
                    "checks_done": checks_done,
                    "checks_total": checks_total,
                    "matching_percent": matching_percent,
                    "checks": checks,
                    "classification_type": row.get("classification_type"),
                    "classification_label_de": row.get("classification_label_de"),
                    "classification_target_table": row.get("classification_target_table"),
                    "storage_concept_status": row.get("storage_concept_status"),
                    "storage_concept_label": row.get("storage_concept_label"),
                    "entity_kind": row.get("entity_kind"),
                    "prematch_label": row.get("prematch_label"),
                    "prematch_entity_id": row.get("prematch_entity_id"),
                    "matching_status": row.get("matching_status"),
                    "matching_quality": row.get("matching_quality"),
                    "matching_score": row.get("matching_score"),
                    "prematch_confidence": row.get("prematch_confidence"),
                    "attachment_count": int(row.get("attachment_count") or 0),
                    "has_attachments": bool(row.get("has_attachments")),
                    "ocr_ready": bool(row.get("ocr_ready")),
                    "is_ready_for_stage_list": bool(row.get("is_ready_for_stage_list")),
                    "stage_ready_reason_codes": list(row.get("stage_ready_reason_codes") or []),
                    "stage_processing_status": row.get("stage_processing_status"),
                    "processing_state": row.get("processing_state"),
                    "source_folder_id": row.get("source_folder_id"),
                    "source_folder_name": row.get("source_folder_name"),
                    "source_folder_path": row.get("source_folder_path"),
                    "direction": row.get("direction"),
                    "matching_reasons": row.get("matching_reasons") or {},
                    "mail_matching_preview": row.get("mail_matching_preview"),
                    "document_matching_summary": row.get("document_matching_summary"),
                    "invoice_fillable_count": int(row.get("invoice_fillable_count") or 0),
                    "invoice_fillable_total": int(row.get("invoice_fillable_total") or 0),
                    "invoice_duplicate_preview": row.get("invoice_duplicate_preview"),
                    "body_preview": row.get("body_preview"),
                    "iasp_related": bool(row.get("iasp_related")),
                    "iasp_mandant_invoice": bool(row.get("iasp_mandant_invoice")),
                }
            )
        return {
            "run_id": run_id,
            "mailbox": state.get("mailbox") or "",
            "started_at": start,
            "last_event_at": last_event,
            "elapsed_ms": elapsed_ms,
            "first_mail_latency_ms": state.get("first_mail_latency_ms"),
            "mails_read": mails_read,
            "mails_per_second": mails_per_second,
            "currently_processing_message_id": current_msg_id,
            "phase_reason": state.get("phase_reason"),
            "ocr_blocked_reason": state.get("ocr_blocked_reason"),
            "ocr_alert": state.get("ocr_alert"),
            "items": out_items,
        }


def _compute_reconstruction_gate(db: Session, *, run_id: UUID) -> dict[str, Any]:
    item_rows = db.execute(
        select(MailStageItem.id, MailStageItem.matching_status)
        .where(
            MailStageItem.run_id == run_id,
            MailStageItem.deleted_at.is_(None),
            MailStageItem.processing_state == "staged",
        )
    ).all()
    item_ids = [row[0] for row in item_rows]
    if not item_ids:
        return {
            "consistency_status": "not_applicable",
            "decision_mode": "linear_reclass_cache",
            "missing_features_count": 0,
            "unresolved_matching_count": 0,
            "staged_items": 0,
        }
    unresolved_matching = sum(1 for _, matching_status in item_rows if str(matching_status or "") not in {"matched", "needs_review", "unmatched"})
    att_rows = db.execute(
        select(MailStageAttachment.ocr_status, MailStageAttachment.extracted_features)
        .where(
            MailStageAttachment.mail_stage_item_id.in_(item_ids),
            MailStageAttachment.deleted_at.is_(None),
        )
    ).all()
    missing_features = 0
    for ocr_status, extracted_features in att_rows:
        if str(ocr_status or "") != "done":
            continue
        features = dict(extracted_features or {})
        if not features or not str(features.get("classification_hint") or "").strip():
            missing_features += 1
    consistency_status = "ok" if (missing_features == 0 and unresolved_matching == 0) else "incomplete"
    return {
        "consistency_status": consistency_status,
        "decision_mode": "linear_reclass_cache",
        "missing_features_count": int(missing_features),
        "unresolved_matching_count": int(unresolved_matching),
        "staged_items": int(len(item_rows)),
    }


def build_run_progress(db: Session, *, run_id: UUID) -> dict[str, Any]:
    run = get_stage_run(db, run_id)
    live = build_run_live_log(run_id=run_id)
    stale_after_seconds = RUN_STALE_AFTER_SECONDS_DEFAULT
    is_stale, stale_for_seconds = _run_stale_info(run, stale_after_seconds=stale_after_seconds)
    item_counts_rows = db.execute(
        select(MailStageItem.processing_state, func.count(MailStageItem.id))
        .where(
            MailStageItem.run_id == run.id,
            MailStageItem.deleted_at.is_(None),
        )
        .group_by(MailStageItem.processing_state)
    ).all()
    item_counts: dict[str, int] = {str(k): int(v) for k, v in item_counts_rows}
    total_items = int(sum(item_counts.values()))

    attachment_counts_rows = db.execute(
        select(MailStageAttachment.ocr_status, func.count(MailStageAttachment.id))
        .join(MailStageItem, MailStageAttachment.mail_stage_item_id == MailStageItem.id)
        .where(
            MailStageItem.run_id == run.id,
            MailStageItem.deleted_at.is_(None),
            MailStageAttachment.deleted_at.is_(None),
        )
        .group_by(MailStageAttachment.ocr_status)
    ).all()
    attachment_counts: dict[str, int] = {str(k): int(v) for k, v in attachment_counts_rows}
    attachment_total = int(sum(attachment_counts.values()))
    attachment_done = int(attachment_counts.get("done") or 0)
    attachment_failed = int(attachment_counts.get("failed") or 0)

    matched = int(
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.run_id == run.id,
                MailStageItem.deleted_at.is_(None),
                MailStageItem.matching_status == "matched",
            )
        ).scalar_one()
        or 0
    )
    needs_review = int(
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.run_id == run.id,
                MailStageItem.deleted_at.is_(None),
                MailStageItem.matching_status == "needs_review",
            )
        ).scalar_one()
        or 0
    )
    unmatched = int(
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.run_id == run.id,
                MailStageItem.deleted_at.is_(None),
                MailStageItem.matching_status == "unmatched",
            )
        ).scalar_one()
        or 0
    )

    persisted = int((item_counts.get("matched_confirmed") or 0) + (item_counts.get("committed") or 0))
    upserted = int((run.total_inserted or 0) + (run.total_already_present or 0))
    discovery_total = int(max(run.total_messages_with_attachments or 0, upserted))
    current_phase = "queued"
    phase_reason = live.get("phase_reason")
    if run.status == "running":
        if run.processed_folders < run.total_folders:
            current_phase = "ingest"
            phase_reason = "reading_mailbox_folders_and_messages"
        elif attachment_total > 0 and attachment_done < attachment_total:
            current_phase = "ocr"
            phase_reason = "attachment_ocr_in_progress"
        elif matched + needs_review + unmatched > 0:
            current_phase = "matching"
            phase_reason = "matching_entities_and_documents"
        else:
            current_phase = "persist"
            phase_reason = "persisting_stage_and_archive"
        if is_stale:
            phase_reason = "stale_no_progress"
    elif run.status in {"done", "failed", "cancelled", "paused"}:
        current_phase = run.status
        phase_reason = run.last_error

    phases = {
        "discovery": {
            "processed": int(run.total_messages_seen or 0),
            "total": int(run.total_messages_seen or 0),
            "failed": int(run.total_failed or 0),
            "remaining": 0,
        },
        "upsert": {
            "processed": upserted,
            "total": discovery_total,
            "failed": int(run.total_failed or 0),
            "remaining": max(0, discovery_total - upserted),
        },
        "ocr": {
            "processed": attachment_done,
            "total": attachment_total,
            "failed": attachment_failed,
            "remaining": max(0, attachment_total - attachment_done - attachment_failed),
        },
        "matching": {
            "processed": matched + needs_review + unmatched,
            "total": total_items,
            "failed": 0,
            "remaining": max(0, total_items - (matched + needs_review + unmatched)),
        },
        "persist": {
            "processed": persisted,
            "total": total_items,
            "failed": 0,
            "remaining": max(0, total_items - persisted),
        },
    }
    reconstruction_gate = _compute_reconstruction_gate(db, run_id=run.id)
    ocr_alert = live.get("ocr_alert")
    ocr_blocked_reason = live.get("ocr_blocked_reason")
    if attachment_failed > 0 and not ocr_alert:
        failed_flag_rows: list[list[str]] = []
        failed_sample_ids: list[str] = []
        failed_rows = db.execute(
            select(MailStageAttachment.id, MailStageAttachment.extracted_features)
            .join(MailStageItem, MailStageAttachment.mail_stage_item_id == MailStageItem.id)
            .where(
                MailStageItem.run_id == run.id,
                MailStageItem.deleted_at.is_(None),
                MailStageAttachment.deleted_at.is_(None),
                MailStageAttachment.ocr_status == "failed",
            )
            .limit(100)
        ).all()
        for att_id, features in failed_rows:
            feats = features if isinstance(features, dict) else {}
            flags = [str(x) for x in list(feats.get("analysis_flags") or [])]
            failed_flag_rows.append(flags)
            if len(failed_sample_ids) < 5:
                bucket = classify_ocr_failure_bucket(flags)
                if bucket in {"vision_quota_429", "local_ocr_error", "vision_api_error"}:
                    failed_sample_ids.append(str(att_id))
        if failed_flag_rows:
            breakdown = build_ocr_failure_breakdown(failed_flag_rows)
            ocr_alert = build_ocr_alert(
                breakdown,
                sample_attachment_ids=failed_sample_ids,
                live_openai=probe_openai_live_status(),
            )
            if int(breakdown.get("vision_quota_429") or 0) > 0:
                ocr_blocked_reason = "openai_quota"
    return {
        "run_id": run.id,
        "mailbox": run.mailbox,
        "status": run.status,
        "current_phase": current_phase,
        "phase_reason": phase_reason,
        "last_progress_at": live.get("last_event_at") or run.updated_at,
        "is_stale": is_stale,
        "stale_for_seconds": stale_for_seconds,
        "phases": phases,
        "reconstruction_gate": reconstruction_gate,
        "ocr_blocked_reason": ocr_blocked_reason,
        "ocr_alert": ocr_alert,
        "counters": {
            "messages_seen": int(run.total_messages_seen or 0),
            "messages_with_attachments": int(run.total_messages_with_attachments or 0),
            "inserted": int(run.total_inserted or 0),
            "already_present": int(run.total_already_present or 0),
            "failed": int(run.total_failed or 0),
            "folders_processed": int(run.processed_folders or 0),
            "folders_total": int(run.total_folders or 0),
        },
        "item_counts": item_counts,
        "attachment_counts": attachment_counts,
    }


def update_run_status(db: Session, *, run_id: UUID, status: str) -> MailStageRun:
    if status not in RUN_STATUSES:
        raise ValueError("Unsupported run status")
    run = get_stage_run(db, run_id)
    run.status = status
    if status == "running" and run.started_at is None:
        run.started_at = datetime.now(UTC)
    if status == "running":
        run.last_error = None
    if status in {"done", "failed", "cancelled"}:
        run.finished_at = datetime.now(UTC)
    db.commit()
    db.refresh(run)
    return run


def _ingest_single_mail_into_stage(
    db: Session,
    *,
    run_id: UUID,
    client: GraphMailClient,
    msg: Any,
    folder_id: str,
    folder_path: str,
    queue_row: Any | None = None,
) -> None:
    run = get_stage_run(db, run_id)
    if _mail_folder_row_blocked(source_folder_path=folder_path, source_folder_name=folder_path.split("/")[-1] if folder_path else None):
        if queue_row is not None:
            db.execute(delete(MailToClassify).where(MailToClassify.id == queue_row.id))
            db.flush()
        _live_mail_upsert(
            run_id=run.id,
            mailbox=run.mailbox,
            message_id=msg.id,
            subject=getattr(msg, "subject", None),
            sender=getattr(msg, "sender_email", None) or getattr(msg, "sender_name", None),
            received_at=str(getattr(msg, "received_at", "") or "").strip() or None,
            mail_state="skipped_blocked_folder",
            in_stage=False,
            stage_match_reason="folder_blocklist",
        )
        return
    try:
        # === UNIFIED SCAN PIPELINE ===
        # Every mail goes through the same steps. Dedup happens
        # at file level (local-first), text level (text-first OCR)
        # and entity level via content_hash inside the matchers.
        # `manual_override` on the row protects user-selected
        # fields (classification, entity, prematch, status) from
        # being overwritten by the auto pipeline.

        # Step 1: Stage lookup (find or prepare to create row)
        _live_mail_check_update(
            run_id=run.id,
            mailbox=run.mailbox,
            message_id=msg.id,
            check_name="stage_lookup",
            status="running",
            percent=15,
            detail="checking_stage_by_mailbox_and_message_id",
        )
        existing = _resolve_stage_item_for_ingest(
            db,
            mailbox=run.mailbox,
            message_id=msg.id,
        )
        row_reused = existing is not None
        lookup_reason = "row_reused" if row_reused else "row_created"
        _live_mail_upsert(
            run_id=run.id,
            mailbox=run.mailbox,
            message_id=msg.id,
            subject=msg.subject,
            sender=msg.sender_email or msg.sender_name,
            received_at=msg.received_at,
            mail_state="stage_checked",
            in_stage=row_reused,
            stage_item_id=str(existing.id) if existing else None,
            stage_match_reason=lookup_reason,
        )
        _live_mail_check_update(
            run_id=run.id,
            mailbox=run.mailbox,
            message_id=msg.id,
            check_name="stage_lookup",
            status="done",
            percent=100,
            detail=lookup_reason,
        )

        # Step 2: Attachment metadata from Graph
        raw_attachment_meta: list[Any] = []
        non_inline_attachment_meta: list[Any] = []
        if msg.has_attachments:
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name="attachment_fetch",
                status="running",
                percent=30,
                detail="loading_attachments_from_graph",
            )
            raw_attachment_meta = client.list_attachments(run.mailbox, msg.id)
            non_inline_attachment_meta = _filter_processable_file_attachments(raw_attachment_meta)
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name="attachment_fetch",
                status="done",
                percent=100,
                detail=f"attachments_loaded:{len(non_inline_attachment_meta)}",
            )
        else:
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name="attachment_fetch",
                status="skipped",
                percent=100,
                detail="attachments_loaded:0_no_attachments",
            )

        # Step 3: Row create or metadata refresh (never overwrites user-protected fields)
        # Sanitize raw Graph text before any DB write — lone Unicode surrogates crash psycopg UTF-8 encoding.
        _safe_preview = _sanitize_text(msg.body_preview)
        signature = _extract_signature(_safe_preview)
        folder_name = folder_path.split("/")[-1] if folder_path else folder_id
        if existing is None:
            item = MailStageItem(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                internet_message_id=msg.internet_message_id,
                conversation_id=msg.conversation_id,
                source_folder_id=folder_id,
                source_folder_name=folder_name,
                source_folder_path=folder_path,
                graph_parent_folder_id=msg.parent_folder_id or folder_id,
                subject=_sanitize_text(msg.subject),
                sender_name=_sanitize_text(msg.sender_name),
                sender_email=msg.sender_email,
                received_at=msg.received_at,
                sent_at=msg.sent_at,
                body_preview=_safe_preview,
                signature_text=signature,
                classification_type="other",
                entity_kind="unknown",
                matching_status="needs_review",
                has_attachments=len(non_inline_attachment_meta) > 0,
                attachment_count=len(non_inline_attachment_meta),
                processing_state="staged",
            )
            db.add(item)
            db.flush()
            run.total_inserted += 1
            _live_mail_upsert(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                subject=msg.subject,
                sender=msg.sender_email or msg.sender_name,
                received_at=msg.received_at,
                mail_state="stage_row_created",
                in_stage=True,
                stage_item_id=str(item.id),
                stage_match_reason="row_created",
            )
        else:
            item = existing
            previous_processing_state = str(item.processing_state or "")
            if item.processing_state != "staged":
                item.processing_state = "staged"
                item.committed_at = None
                _live_mail_upsert(
                    run_id=run.id,
                    mailbox=run.mailbox,
                    message_id=msg.id,
                    subject=msg.subject,
                    sender=msg.sender_email or msg.sender_name,
                    received_at=msg.received_at,
                    mail_state="reopened_for_reclassification",
                    in_stage=True,
                    stage_item_id=str(item.id),
                    stage_match_reason=f"reopened_from:{previous_processing_state}",
                )
            item.run_id = run.id
            item.source_folder_id = folder_id
            item.source_folder_path = folder_path
            item.source_folder_name = folder_name
            item.graph_parent_folder_id = msg.parent_folder_id or folder_id
            item.subject = _sanitize_text(msg.subject)
            item.sender_name = _sanitize_text(msg.sender_name)
            item.sender_email = msg.sender_email
            item.received_at = msg.received_at
            item.sent_at = msg.sent_at
            item.body_preview = _safe_preview
            item.conversation_id = msg.conversation_id
            item.signature_text = signature
            run.total_already_present += 1

        _sync_stage_item_body_from_graph(
            client,
            mailbox=run.mailbox,
            message_id=msg.id,
            item=item,
            graph_preview=msg.body_preview,
        )

        # Step 4: Persist attachments (local-first skip inside helper)
        if non_inline_attachment_meta:
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name="ocr",
                status="running",
                percent=70,
                detail="storing_attachment_payloads",
            )
            ingest_stats = _ingest_stage_item_attachments(
                db,
                client=client,
                item=item,
                attachment_meta=raw_attachment_meta,
            )
            run.total_failed += int(ingest_stats.get("failed") or 0)
            _apply_graph_attachment_truth_on_item(
                db,
                item,
                graph_has_attachments=bool(msg.has_attachments),
                attachment_meta=raw_attachment_meta,
            )
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name="ocr",
                status="done",
                percent=100,
                detail=f"attachments_stored:{int(ingest_stats.get('stored') or 0)}",
            )
        else:
            _apply_graph_attachment_truth_on_item(
                db,
                item,
                graph_has_attachments=bool(msg.has_attachments),
                attachment_meta=raw_attachment_meta,
            )
            persisted_count = int(item.attachment_count or 0)
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name="ocr",
                status="skipped" if persisted_count == 0 else "done",
                percent=100,
                detail=f"attachments_stored:{persisted_count}",
            )

        # Step 5: Classification + identity (auto path skips user-locked fields)
        attachment_names = [a.name for a in non_inline_attachment_meta if a.name]
        persisted_attachment_names = [
            str(att.attachment_name or "").strip()
            for att in list_stage_attachments(db, item_id=item.id)
            if str(att.attachment_name or "").strip()
        ]
        if persisted_attachment_names:
            attachment_names = persisted_attachment_names
        body_hints = _extract_recipient_hints(msg.body_preview)
        graph_recipients = list(getattr(msg, "to_recipients", None) or [])
        recipient_hints = _merge_recipient_address_hints(
            graph_to_recipients=graph_recipients,
            body_recipient_hints=body_hints,
        )
        mail_direction = _infer_mail_direction(
            source_folder_path=folder_path,
            source_folder_name=folder_name,
            sender_email=msg.sender_email,
            mailbox=run.mailbox,
        )
        email_first_cache = _build_email_first_stage_cache(
            sender_email=msg.sender_email,
            sender_name=msg.sender_name,
            subject=msg.subject,
            body_preview=stage_item_mail_body_text(item),
            attachment_names=attachment_names,
            recipient_hints=recipient_hints,
            db=db,
        )
        ingest_defer_classification = False
        ingest_identity_result: dict[str, Any] = {}
        has_user_override = _has_manual_override(item)
        if has_user_override:
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name="doc_classification",
                status="skipped",
                percent=100,
                detail="manual_override_locked",
            )
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name="mail_entity_match",
                status="skipped",
                percent=100,
                detail="manual_override_locked",
            )
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name="mail_classification",
                status="skipped",
                percent=100,
                detail="manual_override_locked",
            )
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name="doc_entity_match",
                status="skipped",
                percent=100,
                detail="manual_override_locked",
            )
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name="master_data_prep",
                status="skipped",
                percent=100,
                detail="manual_override_locked",
            )
            reasons_payload = dict(item.matching_reasons or {})
            reasons_payload["email_first_cache"] = email_first_cache
            reasons_payload["recipient_addresses"] = recipient_hints
            reasons_payload["mail_direction"] = mail_direction
            reasons_payload["counterparty_emails"] = _resolve_matching_context(
                sender_email=msg.sender_email,
                body_preview=stage_item_mail_body_text(item),
                mailbox=run.mailbox,
                source_folder_path=folder_path,
                source_folder_name=folder_name,
                graph_recipients=graph_recipients,
                matching_reasons={
                    "recipient_addresses": recipient_hints,
                    "mail_direction": mail_direction,
                },
            ).get("counterparty_emails") or []
            item.matching_reasons = reasons_payload
        else:
            defer_classification_until_textread = bool(non_inline_attachment_meta)
            if defer_classification_until_textread:
                _live_mail_check_update(
                    run_id=run.id,
                    mailbox=run.mailbox,
                    message_id=msg.id,
                    check_name="doc_classification",
                    status="running",
                    percent=40,
                    detail="deferred_post_textread",
                )
            else:
                _live_mail_check_update(
                    run_id=run.id,
                    mailbox=run.mailbox,
                    message_id=msg.id,
                    check_name="doc_classification",
                    status="running",
                    percent=50,
                    detail="classifying_message",
                )
            identity_result = _apply_identity_first_resolution(
                db,
                item=item,
                sender_email=msg.sender_email,
                sender_name=msg.sender_name,
                subject=msg.subject,
                body_preview=stage_item_mail_body_text(item),
                signature_text=signature,
                attachment_names=attachment_names,
                recipient_hints=recipient_hints,
                mailbox=run.mailbox,
                direction=mail_direction,
                has_attachments=bool(non_inline_attachment_meta),
            )
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name="mail_entity_match",
                status="done",
                percent=100,
                detail=str(identity_result.get("reason") or identity_result.get("state") or ""),
            )
            ingest_identity_result = identity_result
            ingest_defer_classification = defer_classification_until_textread
            if not defer_classification_until_textread:
                classification, cls_source, identity_result = _apply_ingest_mail_classification(
                    db,
                    run=run,
                    msg=msg,
                    item=item,
                    attachment_names=attachment_names,
                    recipient_hints=recipient_hints,
                    mail_direction=mail_direction,
                    email_first_cache=email_first_cache,
                    identity_result=identity_result,
                    folder_path=folder_path,
                    folder_name=folder_name,
                    graph_recipients=graph_recipients,
                    non_inline_attachment_meta=non_inline_attachment_meta,
                )
                ingest_identity_result = identity_result

        # Step 6: OCR enrichment (text-first rule inside helper)
        if _run_cancel_requested(db, run_id=run.id):
            if queue_row is not None:
                queue_row.status = "pending"
                queue_row.last_error = None
            db.commit()
            return
        if not bool(item.has_attachments) or int(item.attachment_count or 0) == 0:
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name="ocr_enrichment",
                status="skipped",
                percent=100,
                detail="no_attachments_text_first",
            )
            enrich_stats = {"ready": 1, "total": 0, "done": 0, "failed": 0, "failed_count": 0}
        else:
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name="ocr_enrichment",
                status="running",
                percent=80,
                detail="processing_attachment_ocr",
            )
            if row_reused and _item_attachments_enrichment_complete(db, item=item):
                enrich_stats = _enrichment_stats_from_item(db, item=item)
                enrich_detail = (
                    f"cache_skip done={enrich_stats['done']}/{enrich_stats['total']} "
                    f"failed={enrich_stats['failed']}"
                )
            else:
                enrich_stats = _run_item_attachment_enrichment(db, item=item, force=False)
                enrich_detail = (
                    f"done={enrich_stats['done']}/{enrich_stats['total']} failed={enrich_stats['failed']}"
                )
            if int(enrich_stats.get("ready") or 0) <= 0 and int(enrich_stats.get("failed_count") or 0) > 0:
                enrich_detail = f"{enrich_detail};partial_ocr_failures"
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name="ocr_enrichment",
                status="done",
                percent=100,
                detail=enrich_detail,
            )

        if not has_user_override and ingest_defer_classification:
            reasons_payload_ocr = dict(item.matching_reasons or {})
            if (
                ingest_identity_result.get("state") == "conflict"
                or reasons_payload_ocr.get("identity_conflict")
            ):
                ocr_texts = [
                    str(a.ocr_text).strip()
                    for a in list_stage_attachments(db, item.id)
                    if a.ocr_text and str(a.ocr_text).strip()
                ]
                if ocr_texts:
                    ingest_identity_result = _apply_identity_first_resolution(
                        db,
                        item=item,
                        sender_email=msg.sender_email,
                        sender_name=msg.sender_name,
                        subject=msg.subject,
                        body_preview=stage_item_mail_body_text(item),
                        signature_text=signature,
                        attachment_names=attachment_names,
                        attachment_texts=ocr_texts,
                        recipient_hints=recipient_hints,
                        mailbox=run.mailbox,
                        direction=mail_direction,
                        has_attachments=bool(non_inline_attachment_meta),
                    )

        if not has_user_override and ingest_defer_classification:
            _apply_ingest_mail_classification(
                db,
                run=run,
                msg=msg,
                item=item,
                attachment_names=attachment_names,
                recipient_hints=recipient_hints,
                mail_direction=mail_direction,
                email_first_cache=email_first_cache,
                identity_result=ingest_identity_result,
                folder_path=folder_path,
                folder_name=folder_name,
                graph_recipients=graph_recipients,
                non_inline_attachment_meta=non_inline_attachment_meta,
            )

        _finalize_item_classification_after_enrichment(db, item)

        # Step 7: Final matching recompute (early-returns under manual_override)
        _recompute_item_matching(db, item)
        from app.services.matchers.email_bool import reapply_missing_prematch_contact_if_exact_email

        reapply_missing_prematch_contact_if_exact_email(
            db,
            item,
            attachment_names=[str(a.attachment_name or "") for a in list_stage_attachments(db, item.id)],
        )
        _live_mail_sync_from_item(
            db,
            run_id=run.id,
            mailbox=run.mailbox,
            message_id=msg.id,
            item=item,
            bump_last_step_at=False,
        )

        from app.forms.master_data_batch import run_step7_for_stage_item

        _live_mail_check_update(
            run_id=run.id,
            mailbox=run.mailbox,
            message_id=msg.id,
            check_name="master_data_prep",
            status="running",
            percent=90,
            detail="master_data_gap_scan",
        )
        step7 = run_step7_for_stage_item(db, item_id=item.id)
        reasons_payload_step7 = dict(item.matching_reasons or {})
        reasons_payload_step7["prepared_enrichments"] = step7.get("prepared_enrichments") or []
        item.matching_reasons = reasons_payload_step7
        _live_mail_check_update(
            run_id=run.id,
            mailbox=run.mailbox,
            message_id=msg.id,
            check_name="master_data_prep",
            status="done",
            percent=100,
            detail=f"enrichments:{len(step7.get('prepared_enrichments') or [])}",
        )

        # Step 8: Sync DB truth into in-memory run live log
        _live_mail_check_update(
            run_id=run.id,
            mailbox=run.mailbox,
            message_id=msg.id,
            check_name="persist",
            status="done",
            percent=100,
            detail=f"stage_item_id:{item.id}",
        )
        _live_mail_sync_from_item(
            db,
            run_id=run.id,
            mailbox=run.mailbox,
            message_id=msg.id,
            item=item,
        )
        mail_state, mail_state_reason = _mail_state_from_enrichment_stats(
            stats=enrich_stats,
            has_attachments=bool(item.has_attachments),
        )
        _live_mail_upsert(
            run_id=run.id,
            mailbox=run.mailbox,
            message_id=msg.id,
            subject=msg.subject,
            sender=msg.sender_email or msg.sender_name,
            received_at=msg.received_at,
            mail_state=mail_state,
            in_stage=True,
            stage_item_id=str(item.id),
            stage_match_reason=mail_state_reason,
        )
        if queue_row is not None:
            queue_row.status = "staged"
            queue_row.stage_item_id = item.id
            queue_row.last_error = None
    except IntegrityError:
        db.rollback()
        run = get_stage_run(db, run_id)
        run.total_messages_seen += 1
        if msg.has_attachments:
            run.total_messages_with_attachments += 1
        if queue_row is not None:
            queue_row.status = "error"
            queue_row.last_error = "integrity_conflict"
        recovered = _resolve_stage_item_for_ingest(db, mailbox=run.mailbox, message_id=msg.id)
        if recovered is None:
            recovered = db.execute(
                select(MailStageItem)
                .where(
                    MailStageItem.mailbox == run.mailbox,
                    MailStageItem.message_id == msg.id,
                    MailStageItem.deleted_at.is_(None),
                )
                .order_by(MailStageItem.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()
        if recovered is not None:
            if queue_row is not None:
                queue_row.status = "staged"
                queue_row.stage_item_id = recovered.id
                queue_row.last_error = None
            _live_mail_sync_from_item(db, run_id=run.id, mailbox=run.mailbox, message_id=msg.id, item=recovered)
            _live_mail_upsert(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                subject=msg.subject,
                sender=msg.sender_email or msg.sender_name,
                received_at=msg.received_at,
                mail_state="reprocessed_after_conflict",
                in_stage=True,
                stage_item_id=str(recovered.id),
                stage_match_reason="integrity_conflict_recovered",
            )
        else:
            run.total_failed += 1
            run.last_error = "integrity_conflict_no_row_recovered"[:2000]
            _live_mail_upsert(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                subject=msg.subject,
                sender=msg.sender_email or msg.sender_name,
                received_at=msg.received_at,
                mail_state="failed",
                stage_match_reason="integrity_conflict_no_row",
            )
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        run = get_stage_run(db, run_id)
        run.total_messages_seen += 1
        if msg.has_attachments:
            run.total_messages_with_attachments += 1
        run.total_failed += 1
        run.last_error = str(exc)[:2000]
        if queue_row is not None:
            queue_row.status = "error"
            queue_row.last_error = str(exc)[:2000]
        _live_mail_upsert(
            run_id=run.id,
            mailbox=run.mailbox,
            message_id=msg.id,
            subject=msg.subject,
            sender=msg.sender_email or msg.sender_name,
            received_at=msg.received_at,
            mail_state="failed",
        )
        for check_name in LIVE_CHECK_ORDER:
            _live_mail_check_update(
                run_id=run.id,
                mailbox=run.mailbox,
                message_id=msg.id,
                check_name=check_name,
                status="failed",
                percent=100 if check_name in {"stage_lookup", "attachment_fetch"} else 0,
                detail=str(exc)[:300],
            )
        db.commit()
    else:
        db.commit()


def run_stage_ingestion_full(db: Session, *, run_id: UUID, top: int = 50) -> MailStageRun:
    max_messages = max(1, min(int(top), 50))
    page_size = max(1, min(max_messages, 50))
    run = get_stage_run(db, run_id)
    if run.status in {"done", "cancelled"}:
        return run
    run.status = "running"
    run.started_at = run.started_at or datetime.now(UTC)
    db.commit()
    _ensure_runtime_document_types(db)
    db.commit()
    _ensure_run_live_state(run_id=run.id, mailbox=run.mailbox, started_at=run.started_at)
    _live_phase_reason(run_id=run.id, mailbox=run.mailbox, reason="starting_ingest")

    if run.mode == "queue":
        return _run_stage_ingestion_from_queue(db, run_id=run_id, top=max_messages)

    client = GraphMailClient()
    mailbox_state = get_or_create_mailbox_state(db, mailbox=run.mailbox)
    mailbox_state.last_run_started_at = datetime.now(UTC)
    mailbox_state.last_run_status = "running"
    db.commit()

    delta_since = None
    if run.mode in {"delta", "cron"}:
        delta_since = _parse_received(mailbox_state.last_seen_received_at)

    _live_phase_reason(run_id=run.id, mailbox=run.mailbox, reason="resolving_allowed_folders")
    allowed_folder_ids, folder_paths = _allowed_folder_scope(client, run.mailbox)
    if not allowed_folder_ids:
        run.status = "failed"
        run.last_error = "No folders matched configured allowlist scope"
        run.finished_at = datetime.now(UTC)
        db.commit()
        db.refresh(run)
        _live_finish_run(run_id=run.id, mailbox=run.mailbox, reason="failed_no_allowed_folders")
        return run
    run.total_folders = len(allowed_folder_ids)
    db.commit()

    try:
        start_idx = 0
        if run.current_folder_id and run.current_folder_id in allowed_folder_ids:
            start_idx = allowed_folder_ids.index(run.current_folder_id)

        for idx in range(start_idx, len(allowed_folder_ids)):
            if int(run.total_messages_seen or 0) >= max_messages:
                break
            if int(run.total_messages_with_attachments or 0) >= max_messages:
                break
            run = get_stage_run(db, run_id)
            if run.status in {"paused", "cancelled"}:
                _live_finish_run(run_id=run.id, mailbox=run.mailbox, reason=f"run_{run.status}")
                return run

            folder_id = allowed_folder_ids[idx]
            folder_path = folder_paths.get(folder_id) or folder_id
            run.current_folder_id = folder_id
            run.current_folder_name = folder_path.split("/")[-1] if folder_path else folder_id
            db.commit()

            next_link = run.next_link if run.current_folder_id == folder_id else None
            while True:
                if int(run.total_messages_seen or 0) >= max_messages:
                    break
                if int(run.total_messages_with_attachments or 0) >= max_messages:
                    break
                run = get_stage_run(db, run_id)
                if run.status in {"paused", "cancelled"}:
                    _live_finish_run(run_id=run.id, mailbox=run.mailbox, reason=f"run_{run.status}")
                    return run

                _live_phase_reason(run_id=run.id, mailbox=run.mailbox, reason=f"reading_folder:{folder_path}")
                page = client.list_folder_messages_page(
                    run.mailbox,
                    folder_id=folder_id,
                    top=page_size,
                    next_link=next_link,
                )
                page_messages = list(page.messages or [])
                page_messages.sort(
                    key=lambda msg: (
                        _invoice_priority_hint(msg.subject, msg.sender_email or msg.sender_name),
                        (_parse_received(msg.received_at).timestamp() if _parse_received(msg.received_at) else 0),
                    ),
                    reverse=True,
                )
                if not page_messages and not next_link:
                    break

                for msg in page_messages:
                    if int(run.total_messages_seen or 0) >= max_messages:
                        run.next_link = None
                        run.current_folder_id = None
                        run.current_folder_name = None
                        _live_phase_reason(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            reason=f"batch_limit_seen_reached:{max_messages}",
                        )
                        next_link = None
                        break
                    msg_received_dt = _parse_received(msg.received_at)
                    if delta_since and msg_received_dt and msg_received_dt <= delta_since:
                        continue
                    run.total_messages_seen += 1
                    _live_mail_upsert(
                        run_id=run.id,
                        mailbox=run.mailbox,
                        message_id=msg.id,
                        subject=msg.subject,
                        sender=msg.sender_email or msg.sender_name,
                        received_at=msg.received_at,
                        mail_state="email_read",
                    )
                    if msg.received_at:
                        run.last_message_received_at = msg.received_at
                    if not msg.has_attachments:
                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="attachment_fetch",
                            status="skipped",
                            percent=100,
                            detail="mail_has_no_attachments_classification_continues",
                        )
                    if msg.has_attachments and int(run.total_messages_with_attachments or 0) >= max_messages:
                        run.next_link = None
                        run.current_folder_id = None
                        run.current_folder_name = None
                        _live_phase_reason(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            reason=f"batch_limit_reached:{max_messages}",
                        )
                        next_link = None
                        break
                    if msg.has_attachments:
                        run.total_messages_with_attachments += 1

                    _ingest_single_mail_into_stage(
                        db,
                        run_id=run_id,
                        client=client,
                        msg=msg,
                        folder_id=folder_id,
                        folder_path=folder_path,
                    )

                next_link = page.next_link
                if int(run.total_messages_seen or 0) >= max_messages:
                    next_link = None
                if int(run.total_messages_with_attachments or 0) >= max_messages:
                    next_link = None
                run.next_link = next_link
                db.commit()
                if next_link:
                    continue
                break

            run.next_link = None
            run.processed_folders = max(run.processed_folders, idx + 1)
            db.commit()

        # Completion barrier + finalize (shared with queue mode).
        return _finalize_stage_run_after_ingest(db, run_id=run_id)
    except Exception as exc:  # noqa: BLE001
        run = get_stage_run(db, run_id)
        run.status = "failed"
        run.last_error = str(exc)[:2000]
        run.finished_at = datetime.now(UTC)
        mailbox_state = get_or_create_mailbox_state(db, mailbox=run.mailbox)
        mailbox_state.last_run_finished_at = datetime.now(UTC)
        mailbox_state.last_run_status = "failed"
        mailbox_state.last_run_error = str(exc)[:2000]
        db.commit()
        db.refresh(run)
        _live_finish_run(run_id=run.id, mailbox=run.mailbox, reason="failed")
        return run


def scan_mailbox_stage1(db: Session, *, mailbox: str, folder: str = "inbox", top: int = 50) -> dict[str, Any]:
    del folder
    run = create_stage_run(db, mailbox=mailbox, mode="compat")
    run = run_stage_ingestion_full(db, run_id=run.id, top=top)
    return {
        "scanned": run.total_messages_with_attachments,
        "inserted": run.total_inserted,
        "skipped_existing_messages": run.total_already_present,
        "mailbox": run.mailbox,
    }


def build_reconciliation(db: Session, *, mailbox: str, top: int = 200) -> dict[str, Any]:
    client = GraphMailClient()
    allowed_folder_ids, folder_paths = _allowed_folder_scope(client, mailbox)
    graph_total_messages = 0
    graph_messages_with_attachments = 0
    for folder_id in allowed_folder_ids:
        next_link = None
        while True:
            page = client.list_folder_messages_page(
                mailbox,
                folder_id=folder_id,
                top=top,
                next_link=next_link,
            )
            graph_total_messages += len(page.messages)
            graph_messages_with_attachments += sum(1 for m in page.messages if m.has_attachments)
            next_link = page.next_link
            if not next_link:
                break

    stage_total_items = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.mailbox == mailbox,
                MailStageItem.deleted_at.is_(None),
                MailStageItem.source_folder_id.in_(allowed_folder_ids) if allowed_folder_ids else True,
            )
        ).scalar_one()
        or 0
    )
    stage_total_attachments = (
        db.execute(
            select(func.count(MailStageAttachment.id))
            .join(MailStageItem, MailStageAttachment.mail_stage_item_id == MailStageItem.id)
            .where(
                MailStageItem.mailbox == mailbox,
                MailStageItem.deleted_at.is_(None),
                MailStageAttachment.deleted_at.is_(None),
                MailStageItem.source_folder_id.in_(allowed_folder_ids) if allowed_folder_ids else True,
            )
        ).scalar_one()
        or 0
    )
    duplicate_stage_attachments = (
        db.execute(
            select(func.count(MailStageAttachment.id)).where(
                MailStageAttachment.deleted_at.is_(None),
                MailStageAttachment.is_duplicate.is_(True),
            )
        ).scalar_one()
        or 0
    )

    return {
        "mailbox": mailbox,
        "graph_total_messages": graph_total_messages,
        "graph_messages_with_attachments": graph_messages_with_attachments,
        "stage_total_items": int(stage_total_items),
        "stage_total_attachments": int(stage_total_attachments),
        "missing_messages_with_attachments": max(0, graph_messages_with_attachments - int(stage_total_items)),
        "duplicate_stage_attachments": int(duplicate_stage_attachments),
        "scope_folder_ids": allowed_folder_ids,
        "scope_folder_paths": [folder_paths.get(fid, fid) for fid in allowed_folder_ids],
    }


def list_stage_items(
    db: Session,
    *,
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    matching_status: str | None = None,
    source_folder_id: str | None = None,
    run_id: UUID | None = None,
    include_processed: bool = False,
    ready_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[MailStageItem]:
    # MEMBERSHIP CONTRACT (mailstage-master-konsolidiert, Stage-1 SoT):
    #   Stage-1 visibility = MailStageItem.deleted_at IS NULL
    #                        AND NOT EXISTS committed documents_email row for (mailbox, message_id).
    #   The following inputs are intentionally NOT applied as membership filters:
    #     - processing_state (rein Anzeige-Status)
    #     - run_id (nur diagnostisch)
    #     - matching_status (UI-Sichtfilter, clientseitig)
    #     - attachment_count / is_ready_for_stage_list / ready_only (UI-Sichtfilter)
    #     - include_processed (legacy parameter; ignored)
    #   Only optional UI sub-filters (q, classification_type, entity_kind,
    #   source_folder_id) are applied to allow human-driven narrowing.
    ensure_mail_stage_attachments_schema(db)
    stmt = select(MailStageItem).where(MailStageItem.deleted_at.is_(None))
    if classification_type:
        normalized = _effective_doc_type_code(classification_type)
        aliases = _classification_aliases(normalized)
        stmt = stmt.where(MailStageItem.classification_type.in_(aliases))
    if entity_kind:
        stmt = stmt.where(MailStageItem.entity_kind == entity_kind)
    if source_folder_id:
        stmt = stmt.where(MailStageItem.source_folder_id == source_folder_id)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                MailStageItem.subject.ilike(needle),
                MailStageItem.sender_name.ilike(needle),
                MailStageItem.sender_email.ilike(needle),
                MailStageItem.body_preview.ilike(needle),
                MailStageItem.prematch_label.ilike(needle),
                MailStageItem.source_folder_name.ilike(needle),
            )
        )
    # Reconnect fallback only: when run_id is provided, scope rows to that run session.
    if run_id is not None:
        stmt = stmt.where(MailStageItem.run_id == run_id)
    # Note: parameters `matching_status`, `include_processed`,
    # `ready_only` accepted only for backward compatibility and are NOT applied
    # to the SQL WHERE. See SoT contract above.
    _ = (matching_status, include_processed, ready_only)
    stmt = stmt.order_by(MailStageItem.created_at.asc())
    committed_state_values = {"matched_confirmed", "committed"}
    valid_codes = _valid_document_type_codes(db)

    # Important: apply documents_email exclusion before final pagination window.
    # We fetch stage rows in deterministic chunks and build the visible list
    # (SoT-visible rows) before applying `offset` and `limit` to that visible
    # stream. This prevents false-empty first pages when old staged rows are
    # mostly committed/excluded.
    chunk_size = max(200, min(int(limit or 200) * 3, 2000))
    target_limit = max(1, min(limit, 50))
    target_offset = max(0, int(offset))
    db_offset = 0
    scanned = 0
    max_scanned = max(6000, target_offset + target_limit * 10)
    visible_rows: list[MailStageItem] = []
    visible_skipped = 0

    while len(visible_rows) < target_limit and scanned < max_scanned:
        batch = db.execute(
            stmt.offset(db_offset).limit(chunk_size)
        ).scalars().all()
        if not batch:
            break
        db_offset += len(batch)
        scanned += len(batch)

        mailbox_message_keys = {(str(row.mailbox or ""), str(row.message_id or "")) for row in batch}
        committed_keys: set[tuple[str, str]] = set()
        if mailbox_message_keys:
            message_ids = sorted({message_id for _, message_id in mailbox_message_keys if message_id})
            mailboxes = sorted({mailbox for mailbox, _ in mailbox_message_keys if mailbox})
            if message_ids and mailboxes:
                committed_rows = db.execute(
                    select(
                        DocumentsEmail.mailbox,
                        DocumentsEmail.message_id_o365,
                        DocumentsEmail.processing_state,
                        DocumentsEmail.classification_type,
                    ).where(
                        DocumentsEmail.deleted_at.is_(None),
                        DocumentsEmail.mailbox.in_(mailboxes),
                        DocumentsEmail.message_id_o365.in_(message_ids),
                    )
                ).all()
                for mailbox, message_id, processing_state, classification_type in committed_rows:
                    if str(processing_state or "") not in committed_state_values:
                        continue
                    code = _effective_doc_type_code(str(classification_type or ""))
                    if code not in valid_codes:
                        continue
                    committed_keys.add((str(mailbox or ""), str(message_id or "")))

        for row in batch:
            key = (str(row.mailbox or ""), str(row.message_id or ""))
            if key in committed_keys:
                continue
            if visible_skipped < target_offset:
                visible_skipped += 1
                continue
            visible_rows.append(row)
            if len(visible_rows) >= target_limit:
                break

    rows = visible_rows
    item_ids = [row.id for row in rows]
    attachment_rows: list[tuple[UUID, str]] = []
    attachment_entities_by_item: dict[UUID, list[MailStageAttachment]] = {}
    if item_ids:
        attachment_rows = db.execute(
            select(MailStageAttachment.mail_stage_item_id, MailStageAttachment.ocr_status).where(
                MailStageAttachment.mail_stage_item_id.in_(item_ids),
                MailStageAttachment.deleted_at.is_(None),
                _commit_included_attachment_clause(),
            )
        ).all()
        attachment_entities = db.execute(
            select(MailStageAttachment).where(
                MailStageAttachment.mail_stage_item_id.in_(item_ids),
                MailStageAttachment.deleted_at.is_(None),
                _commit_included_attachment_clause(),
            )
        ).scalars().all()
        for att in attachment_entities:
            attachment_entities_by_item.setdefault(att.mail_stage_item_id, []).append(att)
    attachment_status_by_item: dict[UUID, list[str]] = {}
    for item_id, ocr_status in attachment_rows:
        attachment_status_by_item.setdefault(item_id, []).append(str(ocr_status or "queued"))

    latest_events_by_item: dict[UUID, MailStageActionEvent] = {}
    if item_ids:
        event_rows = db.execute(
            select(MailStageActionEvent)
            .where(MailStageActionEvent.mail_stage_item_id.in_(item_ids))
            .order_by(MailStageActionEvent.created_at.desc())
        ).scalars().all()
        for ev in event_rows:
            if ev.mail_stage_item_id not in latest_events_by_item:
                latest_events_by_item[ev.mail_stage_item_id] = ev
    run_status_by_id: dict[UUID, dict[str, Any]] = {}
    run_ids = [row.run_id for row in rows if row.run_id]
    if run_ids:
        run_rows = db.execute(
            select(MailStageRun).where(MailStageRun.id.in_(run_ids))
        ).scalars().all()
        for run in run_rows:
            is_stale, stale_for_seconds = _run_stale_info(
                run,
                stale_after_seconds=RUN_STALE_AFTER_SECONDS_DEFAULT,
            )
            run_status_by_id[run.id] = {
                "status": run.status,
                "is_stale": is_stale,
                "stale_for_seconds": stale_for_seconds,
            }

    codes = {_effective_doc_type_code(row.classification_type) for row in rows}
    label_by_code: dict[str, str] = {}
    doc_type_id_by_code: dict[str, uuid.UUID] = {}
    if codes:
        type_rows = db.execute(
            text(
                "SELECT code::text AS code, label_de, id::text AS id "
                "FROM document_types WHERE code::text IN :codes AND deleted_at IS NULL"
            ).bindparams(bindparam("codes", expanding=True)),
            {"codes": list(codes)},
        ).all()
        for code, label_de, type_id in type_rows:
            code_text = str(code or "").strip()
            if not code_text:
                continue
            label_by_code[code_text] = str(label_de or code_text)
            doc_type_id_by_code[code_text] = UUID(str(type_id))
    target_by_code: dict[str, str] = {}
    try:
        target_rows = db.execute(
            text(
                "SELECT code::text AS code, "
                "COALESCE(storage_data_table, storage_target_table, 'documents') AS storage_data_table "
                "FROM document_types WHERE code::text IN :codes"
            ).bindparams(bindparam("codes", expanding=True)),
            {"codes": list(codes) or ["other"]},
        ).all()
        target_by_code = {str(code): str(target or "documents") for code, target in target_rows}
    except Exception:
        # Ensure the session leaves the aborted-transaction state before
        # any further read happens; otherwise every subsequent query in this
        # request fails with InFailedSqlTransaction and the API returns 500
        # while the Stage-1 list silently shows zero rows in the UI.
        db.rollback()
        try:
            target_rows = db.execute(
                text(
                    "SELECT code::text AS code, COALESCE(storage_target_table, 'documents') AS storage_target_table "
                    "FROM document_types WHERE code::text IN :codes"
                ).bindparams(bindparam("codes", expanding=True)),
                {"codes": list(codes) or ["other"]},
            ).all()
            target_by_code = {str(code): str(target or "documents") for code, target in target_rows}
        except Exception:
            db.rollback()
            target_by_code = {}
    hydrated_rows: list[MailStageItem] = []
    for row in rows:
        code = _effective_doc_type_code(row.classification_type)
        row.classification_type = code
        row.classification_label_de = label_by_code.get(code) or code
        row.classification_target_table = target_by_code.get(code) or _classification_storage_table(db, code)
        status, label = _storage_concept_status(code)
        row.storage_concept_status = status
        row.storage_concept_label = label
        row.existing_document_id_for_type = None
        row.existing_document_valid_until = None
        owner_id_raw = (row.prematch_entity_id or "").strip()
        owner_id = UUID(owner_id_raw) if re.fullmatch(r"[0-9a-fA-F-]{36}", owner_id_raw) else None
        owner_kind = (
            OwnerKind.supplier.value
            if row.entity_kind == "lieferant"
            else (OwnerKind.customer.value if row.entity_kind in {"kunde", "mandant"} else OwnerKind.contractor.value)
        )
        doc_type_id = doc_type_id_by_code.get(code)
        if owner_id and doc_type_id:
            existing_entity_doc = db.execute(
                select(Document)
                .where(
                    Document.deleted_at.is_(None),
                    Document.owner_kind == owner_kind,
                    Document.owner_id == owner_id,
                    Document.document_type_id == doc_type_id,
                )
                .order_by(Document.valid_until.desc().nullslast(), Document.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()
            if existing_entity_doc is not None:
                row.existing_document_id_for_type = str(existing_entity_doc.id)
                row.existing_document_valid_until = (
                    existing_entity_doc.valid_until.isoformat() if existing_entity_doc.valid_until else None
                )
        att_statuses = attachment_status_by_item.get(row.id, [])
        attachments_total = len(att_statuses)
        attachments_done = sum(1 for s in att_statuses if s == "done")
        attachments_failed = sum(1 for s in att_statuses if s == "failed")
        row.attachment_count = attachments_total
        row.has_attachments = attachments_total > 0
        row.ocr_done_count = attachments_done
        row.ocr_failed_count = attachments_failed
        row.ocr_total_count = attachments_total
        has_documents = attachments_total > 0
        latest_event = latest_events_by_item.get(row.id)
        run_state = run_status_by_id.get(row.run_id) if row.run_id else None
        check_hits = 0
        total_checks = len(MATCHING_CHECK_KEYS)
        reasons_list = []
        if isinstance(row.matching_reasons, dict):
            maybe_reasons = row.matching_reasons.get("reasons")
            if isinstance(maybe_reasons, list):
                reasons_list = [str(x or "") for x in maybe_reasons]
        row.identity_source = (
            str(row.matching_reasons.get("identity_source"))
            if isinstance(row.matching_reasons, dict) and row.matching_reasons.get("identity_source") is not None
            else None
        )
        row.identity_conflict = bool(
            row.matching_reasons.get("identity_conflict")
            if isinstance(row.matching_reasons, dict)
            else False
        )
        row.classification_source = (
            str(row.matching_reasons.get("classification_source"))
            if isinstance(row.matching_reasons, dict) and row.matching_reasons.get("classification_source") is not None
            else None
        )
        for check_key in MATCHING_CHECK_KEYS:
            if any(reason.startswith(check_key) for reason in reasons_list):
                check_hits += 1
        row.ocr_ready = (attachments_total == 0) or (
            attachments_done == attachments_total and attachments_failed == 0
        )
        row.invoice_fillable_count = 0
        row.invoice_fillable_total = len(INVOICE_PREFILL_FIELDS)
        row.document_fillable_count = 0
        row.document_fillable_total = len(DOCUMENT_PREFILL_FIELDS)
        row.invoice_finalize_complete = False
        for att in attachment_entities_by_item.get(row.id, []):
            features = dict(att.extracted_features or {})
            cached_invoice = dict(features.get("invoice_preview_cached") or {})
            cached_document = dict(features.get("document_preview_cached") or {})
            invoice_count, invoice_total = _invoice_fillable_counts_from_features(features)
            invoice_total = max(invoice_total, int(cached_invoice.get("fillable_total") or len(INVOICE_PREFILL_FIELDS)))
            invoice_contract_complete = bool(cached_invoice.get("finalize_contract_complete"))
            document_count = int(cached_document.get("fillable_count") or 0)
            document_total = int(cached_document.get("fillable_total") or len(DOCUMENT_PREFILL_FIELDS))
            if att.ocr_status == "done" and invoice_count == 0 and not cached_invoice.get("prefill"):
                att_code = _effective_doc_type_code(_attachment_classification_code(att, row))
                if att_code in INVOICE_CLASSIFICATIONS:
                    try:
                        invoice_preview = build_attachment_invoice_preview(row, att, allow_llm_fallback=False)
                        invoice_count = int(invoice_preview.get("fillable_count") or 0)
                        invoice_total = int(invoice_preview.get("fillable_total") or len(INVOICE_PREFILL_FIELDS))
                        invoice_contract_complete = bool(
                            dict(invoice_preview.get("finalize_contract") or {}).get("finalize_contract_complete")
                        )
                    except Exception:
                        invoice_count, invoice_total = _invoice_fillable_counts_from_features(features)
                        invoice_contract_complete = bool(cached_invoice.get("finalize_contract_complete"))
            elif att.ocr_status == "done" and invoice_count == 0 and cached_invoice.get("prefill"):
                invoice_count, invoice_total = _invoice_fillable_counts_from_features(features)
            if att.ocr_status == "done" and not cached_document:
                try:
                    document_preview = build_attachment_document_preview(row, att)
                    document_count = int(document_preview.get("fillable_count") or 0)
                    document_total = int(document_preview.get("fillable_total") or len(DOCUMENT_PREFILL_FIELDS))
                except Exception:
                    document_count = int(cached_document.get("fillable_count") or 0)
                    document_total = int(cached_document.get("fillable_total") or len(DOCUMENT_PREFILL_FIELDS))
            row.invoice_fillable_count = max(row.invoice_fillable_count, invoice_count)
            row.invoice_fillable_total = max(row.invoice_fillable_total, invoice_total)
            row.document_fillable_count = max(row.document_fillable_count, document_count)
            row.document_fillable_total = max(row.document_fillable_total, document_total)
            if invoice_contract_complete:
                row.invoice_finalize_complete = True
        classification_ready = bool(str(row.classification_type or "").strip() and _effective_doc_type_code(row.classification_type) not in {"other"})
        matching_ready = str(row.matching_status or "") == "matched"
        is_invoice_type = _effective_doc_type_code(row.classification_type) in INVOICE_CLASSIFICATIONS
        invoice_complete = True
        if is_invoice_type and has_documents:
            invoice_complete = bool(row.invoice_finalize_complete)
        row.is_ready_for_stage_list = bool(has_documents and row.ocr_ready and classification_ready and matching_ready and invoice_complete)
        readiness_reasons = _stage_ready_reason_codes(
            has_attachments=has_documents,
            persisted_count=attachments_total,
            ocr_ready=bool(row.ocr_ready),
            classification_ready=classification_ready,
            matching_ready=matching_ready,
            is_invoice_type=is_invoice_type,
            invoice_finalize_complete=invoice_complete,
        )
        from app.services.matchers.email_bool import (
            build_document_matching_summary,
            build_mail_matching_preview,
            reapply_empty_identity_if_exact_email,
            reapply_missing_prematch_contact_if_exact_email,
        )

        att_entities = attachment_entities_by_item.get(row.id, [])
        attachment_names = [str(att.attachment_name or "") for att in att_entities if str(att.attachment_name or "").strip()]
        reapply_empty_identity_if_exact_email(
            db,
            row,
            attachment_names=attachment_names,
            attachment_texts=[str(att.ocr_text or "") for att in att_entities],
        )
        reapply_missing_prematch_contact_if_exact_email(
            db,
            row,
            attachment_names=attachment_names,
        )
        db.add(row)
        db.flush()
        _reconcile_matching_blockers(row)
        row.mail_matching_preview = build_mail_matching_preview(db, item=row)
        doc_summary = build_document_matching_summary(
            db,
            item=row,
            attachments=att_entities,
        )
        doc_summary["percent"] = _document_fill_percent_from_attachments(
            db,
            item=row,
            attachments=att_entities,
        )
        row.document_matching_summary = doc_summary
        row.invoice_duplicate_preview = _extract_row_invoice_duplicate_preview(row, att_entities)
        for gap in list(row.mail_matching_preview.get("match_gaps") or []) + list(
            row.document_matching_summary.get("match_gaps") or []
        ):
            code = str(gap)
            if code not in readiness_reasons:
                readiness_reasons.append(code)
        row.stage_ready_reason_codes = readiness_reasons
        if not has_documents:
            row.stage_processing_status = "no_documents"
        elif attachments_failed > 0:
            row.stage_processing_status = "error"
        elif row.is_ready_for_stage_list:
            row.stage_processing_status = "ready_for_commit"
        elif not row.ocr_ready:
            row.stage_processing_status = "processing"
        else:
            row.stage_processing_status = "needs_review"
        row.stage_timeline = [
            {
                "stage": "RunWorker",
                "status": (
                    "stale"
                    if run_state and run_state.get("is_stale")
                    else (run_state.get("status") if run_state else "n/a")
                ),
                "detail": (
                    f"stale_for={run_state.get('stale_for_seconds')}s"
                    if run_state and run_state.get("is_stale")
                    else (f"run_status={run_state.get('status')}" if run_state else "run_missing")
                ),
            },
            {"stage": "EmailRead", "status": "done", "detail": "Mail in Stage erfasst"},
            {
                "stage": "AttachmentRead",
                "status": "done",
                "detail": f"{int(row.attachment_count or 0)} Anhänge",
            },
            {
                "stage": "OCR",
                "status": (
                    "done"
                    if attachments_total == 0
                    else (
                        "done"
                        if attachments_total > 0 and attachments_done == attachments_total
                        else ("failed" if attachments_failed > 0 else "processing")
                    )
                ),
                "detail": (
                    "no_attachments_text_first"
                    if attachments_total == 0
                    else f"done={attachments_done} failed={attachments_failed} total={attachments_total}"
                ),
            },
            {
                "stage": "MatchEntities",
                "status": row.matching_status,
                "detail": f"score={row.matching_score if row.matching_score is not None else 'n/a'}",
            },
            {
                "stage": "MatchChecks",
                "status": "done" if check_hits > 0 else "pending",
                "detail": f"{check_hits}/{total_checks} checks erreicht",
            },
            {
                "stage": "Persisted",
                "status": "done" if row.processing_state in {"matched_confirmed", "committed"} else "pending",
                "detail": row.processing_state,
            },
            {
                "stage": "LastAction",
                "status": latest_event.result_status if latest_event else "n/a",
                "detail": latest_event.action_type if latest_event else "none",
            },
        ]
        hydrated_rows.append(row)
    # SoT contract: ready_only intentionally NOT applied here. UI may filter
    # client-side via is_ready_for_stage_list / stage_processing_status output.
    return hydrated_rows


def update_stage_item(db: Session, *, item_id: UUID, patch: dict[str, Any]) -> MailStageItem:
    item = db.get(MailStageItem, item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")

    if "classification_type" in patch and patch.get("classification_type") is not None:
        v = str(patch["classification_type"]).strip()
        exists = db.execute(
            select(DocumentType.id)
            .where(
                DocumentType.code == v,
            )
            .order_by(DocumentType.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if not exists:
            raise ValueError("Unsupported classification_type (must be document_types.code)")
        item.classification_type = v
    if "entity_kind" in patch and patch.get("entity_kind") is not None:
        v = str(patch["entity_kind"]).strip()
        if v not in ENTITY_KINDS:
            raise ValueError("Unsupported entity_kind")
        item.entity_kind = v
    if "prematch_entity_id" in patch:
        item.prematch_entity_id = str(patch["prematch_entity_id"]).strip() or None
    if "prematch_label" in patch:
        item.prematch_label = str(patch["prematch_label"]).strip() or None
    if "prematch_confidence" in patch and patch.get("prematch_confidence") is not None:
        item.prematch_confidence = float(patch["prematch_confidence"])
    if "prematch_reason" in patch and patch.get("prematch_reason") is not None:
        item.prematch_reason = str(patch["prematch_reason"]).strip() or None
    if "matching_status" in patch and patch.get("matching_status") is not None:
        v = str(patch["matching_status"]).strip()
        if v not in MATCHING_STATUSES:
            raise ValueError("Unsupported matching_status")
        item.matching_status = v
    if "matching_reasons" in patch and isinstance(patch.get("matching_reasons"), dict):
        from app.services.mail_stage_matching_contract import set_manual_contact_override, write_entscheidung

        patch_reasons = dict(patch["matching_reasons"])
        if any(
            key in patch_reasons
            for key in ("prematch_contact_id", "mandant_contact_id", "prematch_contact_label")
        ):
            set_manual_contact_override(item)
        write_entscheidung(item, patch_reasons)
        _reconcile_matching_blockers_with_contact(db, item)

    if any(
        key in patch
        for key in ("entity_kind", "prematch_entity_id", "prematch_label", "matching_reasons")
    ):
        from app.services.matchers.email_bool import reapply_missing_prematch_contact_if_exact_email

        patch_attachments_early = list_stage_attachments(db, item_id=item.id)
        reapply_missing_prematch_contact_if_exact_email(
            db,
            item,
            attachment_names=[
                str(att.attachment_name or "")
                for att in patch_attachments_early
                if str(att.attachment_name or "").strip()
            ],
        )
        _reconcile_matching_blockers_with_contact(db, item)

    if "prematch_entity_id" in patch and "matching_status" not in patch:
        # Manual select in the entity dropdown must immediately become commit-ready.
        if item.prematch_entity_id:
            score = (
                float(item.prematch_confidence)
                if item.prematch_confidence is not None
                else 1.0
            )
            item.prematch_confidence = score
            item.matching_status = "matched"
            item.matching_score = score
            item.matching_quality = _quality_from_score(score)
            item.prematch_reason = "manual_entity_selected"
        elif "entity_kind" in patch:
            item.matching_status = "needs_review"
            item.matching_score = None
            item.matching_quality = None
            item.prematch_reason = "manual_entity_kind_selected"
        else:
            item.matching_status = "unmatched"
            item.matching_score = None
            item.matching_quality = None
            item.prematch_reason = "manual_entity_cleared"

    if any(
        key in patch
        for key in ("classification_type", "entity_kind", "prematch_entity_id", "prematch_label", "matching_status")
    ):
        _set_manual_override(item)

    if any(
        key in patch
        for key in ("classification_type", "entity_kind", "prematch_entity_id", "prematch_label", "matching_status", "matching_reasons")
    ):
        _reconcile_matching_blockers_with_contact(db, item)

    _sync_item_attachments_after_item_patch(db, item=item, patch=patch)

    db.commit()
    db.refresh(item)
    # Push DB truth into the in-memory run live log so the Stage-1 UI does not
    # snap user edits back to a stale poll snapshot. Safe no-op when the run's
    # live state has no row for this message (e.g. run already finished).
    if item.run_id is not None:
        try:
            _live_mail_sync_from_item(
                db,
                run_id=item.run_id,
                mailbox=item.mailbox,
                message_id=item.message_id,
                item=item,
                bump_last_step_at=False,
            )
        except Exception:  # noqa: BLE001
            # Live-log sync must never break the API response.
            pass
    from app.services.matchers.email_bool import (
        build_document_matching_summary,
        build_mail_matching_preview,
    )

    _reconcile_matching_blockers(item)
    item.mail_matching_preview = build_mail_matching_preview(db, item=item)
    patch_attachments = list_stage_attachments(db, item.id)
    patch_doc_summary = build_document_matching_summary(
        db,
        item=item,
        attachments=patch_attachments,
    )
    patch_doc_summary["percent"] = _document_fill_percent_from_attachments(
        db,
        item=item,
        attachments=patch_attachments,
    )
    item.document_matching_summary = patch_doc_summary
    return item


def update_stage_attachment(db: Session, *, attachment_id: UUID, patch: dict[str, Any]) -> MailStageAttachment:
    row = db.get(MailStageAttachment, attachment_id)
    if row is None or row.deleted_at is not None:
        raise ValueError("Stage attachment not found")
    item = db.get(MailStageItem, row.mail_stage_item_id)
    if item is None or item.deleted_at is not None:
        raise ValueError("Stage item not found")
    if "exclude_from_commit" in patch and patch.get("exclude_from_commit") is not None:
        row.exclude_from_commit = bool(patch.get("exclude_from_commit"))
    if "exclude_reason_code" in patch:
        reason = str(patch.get("exclude_reason_code") or "").strip() or None
        row.exclude_reason_code = reason
    if row.exclude_from_commit and not row.exclude_reason_code:
        row.exclude_reason_code = "manual_unchecked_in_stage"
    if not row.exclude_from_commit:
        row.exclude_reason_code = None
    if "extracted_classification" in patch and patch.get("extracted_classification") is not None:
        code = str(patch.get("extracted_classification") or "").strip()
        if not code:
            raise ValueError("extracted_classification must not be empty")
        exists = db.execute(
            select(DocumentType.id)
            .where(DocumentType.code == code)
            .order_by(DocumentType.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if not exists:
            raise ValueError("Unsupported extracted_classification (must be document_types.code)")
        _assert_classification_allowed_for_entity(
            db,
            code=code,
            entity_kind=item.entity_kind,
        )
        _apply_attachment_classification(
            db,
            att=row,
            item=item,
            classification_code=code,
            reason="manual_attachment_classification",
        )
        _set_manual_override(item)
    # Per-attachment entity overrides (stored in extracted_features; mail item unchanged)
    _att_entity_keys = ("override_entity_kind", "override_prematch_entity_id", "override_prematch_label")
    if any(k in patch for k in _att_entity_keys):
        features = dict(row.extracted_features or {})
        for key in _att_entity_keys:
            if key in patch:
                val = patch.get(key)
                if val is None:
                    features.pop(key, None)
                else:
                    features[key] = str(val).strip() or None
                    if features[key] is None:
                        features.pop(key, None)
        row.extracted_features = features
    db.commit()
    db.refresh(row)
    if item.run_id is not None:
        try:
            _live_mail_sync_from_item(
                db,
                run_id=item.run_id,
                mailbox=item.mailbox,
                message_id=item.message_id,
                item=item,
                bump_last_step_at=False,
            )
        except Exception:  # noqa: BLE001
            pass
    return row


def _resolve_document_ids_by_hash(db: Session, hashes: list[str]) -> dict[str, UUID]:
    normalized = [str(h or "").strip() for h in hashes if str(h or "").strip()]
    if not normalized:
        return {}
    rows = db.execute(
        select(Document.content_hash, Document.id, Document.file_path)
        .where(
            Document.content_hash.in_(normalized),
            Document.deleted_at.is_(None),
        )
        .order_by(Document.created_at.desc())
    ).all()
    by_hash_any: dict[str, UUID] = {}
    by_hash_local_file: dict[str, UUID] = {}
    for content_hash, doc_id, file_path in rows:
        key = str(content_hash or "").strip()
        if not key:
            continue
        if key not in by_hash_any:
            by_hash_any[key] = doc_id
        if key not in by_hash_local_file and str(file_path or "").strip():
            try:
                if Path(str(file_path)).exists():
                    by_hash_local_file[key] = doc_id
            except Exception:
                pass
    out: dict[str, UUID] = {}
    for key in normalized:
        doc_id = by_hash_local_file.get(key) or by_hash_any.get(key)
        if doc_id:
            out[key] = doc_id
    return out


def _hydrate_attachment_document_links(db: Session, attachments: list[MailStageAttachment]) -> None:
    hash_to_doc_id = _resolve_document_ids_by_hash(db, [str(att.file_hash or "") for att in attachments])
    for att in attachments:
        key = str(att.file_hash or "").strip()
        doc_id = hash_to_doc_id.get(key)
        doc_id_str = str(doc_id) if doc_id else None
        if att.existing_document_id != doc_id_str:
            att.existing_document_id = doc_id_str
        if doc_id and not att.is_duplicate:
            att.is_duplicate = True


def list_stage_attachments(db: Session, item_id: UUID) -> list[MailStageAttachment]:
    ensure_mail_stage_attachments_schema(db)
    rows = db.execute(
        select(MailStageAttachment)
        .where(
            MailStageAttachment.mail_stage_item_id == item_id,
            MailStageAttachment.deleted_at.is_(None),
        )
        .order_by(MailStageAttachment.created_at.desc())
    ).scalars().all()
    _hydrate_attachment_document_links(db, rows)
    return rows


def ensure_stage_attachment_file_available(db: Session, *, attachment_id: UUID) -> MailStageAttachment | None:
    ensure_mail_stage_attachments_schema(db)
    att = db.execute(
        select(MailStageAttachment).where(
            MailStageAttachment.id == attachment_id,
            MailStageAttachment.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if att is None:
        return None
    current_path = Path(str(att.storage_path or ""))
    if current_path.exists():
        return att
    item = db.get(MailStageItem, att.mail_stage_item_id)
    if item is None or item.deleted_at is not None:
        return att
    _repair_missing_attachment_file(db, item=item, att=att)
    return att


def _extract_attachment_features(
    *,
    attachment_name: str | None,
    ocr_text: str | None,
    translation_text_de: str | None = None,
    sender_email: str | None = None,
    sender_name: str | None = None,
    subject_hint: str | None = None,
    body_hint: str | None = None,
    learning_proposal: dict[str, Any] | None = None,
    db=None,
    entity_kind: str | None = None,
    mail_direction: str | None = None,
    mail_classification: str | None = None,
) -> dict[str, Any]:
    text = (translation_text_de or ocr_text or "").strip()
    text_original = (ocr_text or "").strip()
    name = (attachment_name or "").strip()
    invoice_no = _extract_invoice_number_hint(text, db=db)
    amounts = _extract_invoice_amount_breakdown(text, db=db)
    document_blob = " ".join(x for x in [text_original, text] if x).strip()[:8000]
    classification_body = " ".join(x for x in [body_hint, document_blob] if x).strip() or None
    allowed_codes = sorted(set(CLASSIFICATION_TO_DOC_TYPE.values()) | set(CLASSIFICATION_TO_DOC_TYPE.keys()))
    from app.services.matchers.heuristic_engine import FieldEngine, HeuristicEngine, strip_party_from_extraction

    engine = HeuristicEngine()
    class_decision, type_detect = engine.run_attachment_classification(
        db=db,
        subject=subject_hint,
        sender=sender_email,
        body_hint=classification_body,
        attachment_name=name or None,
        text_original=text_original or None,
        text_german=text or None,
        entity_kind=entity_kind,
        mail_direction=mail_direction,
        mail_classification=mail_classification,
        invoke_llm_classify=True,
        allowed_codes=allowed_codes,
        sender_name=sender_name,
        subject_hint=subject_hint,
    )
    final_cls = class_decision.doc_type_code
    cls = class_decision.heuristic_code or final_cls
    arbitration_reason = class_decision.arbitration_reason or ""
    arbitration_flags = list(class_decision.validation_flags or [])
    invoice_date_hint, invoice_date_reason, invoice_date_ambiguous = _extract_invoice_date_hint_with_reason(text)
    out = {
        "invoice_no": invoice_no,
        "invoice_date_hint": invoice_date_hint,
        "invoice_date_reason_code": invoice_date_reason,
        "invoice_date_ambiguous": bool(invoice_date_ambiguous),
        "amount_hint": amounts.get("gross"),
        "amount_gross_hint": amounts.get("gross"),
        "amount_net_hint": amounts.get("net"),
        "amount_vat_hint": amounts.get("vat"),
        "amount_vat_percent_hint": amounts.get("vat_percent"),
        "tax_exchange_hint": bool(amounts.get("tax_exchange")),
        "text_length": len(text),
        "classification_hint": final_cls,
        "classification_hint_heuristic": cls,
        "classification_matcher_source": class_decision.source,
        "classification_buzzword_hits": list(class_decision.buzzword_hits or []),
        "classification_validation_reasons": list(class_decision.validation_reasons or []),
        "invoices_text_original": text_original or None,
        "invoice_text_german": (translation_text_de or "").strip() or None,
        "learning_proposal": dict(learning_proposal or {}),
    }
    if bool(invoice_date_ambiguous):
        out["validation_flags"] = list(out.get("validation_flags") or []) + ["invoice_date_ambiguous"]
    if bool(dict(learning_proposal or {}).get("_learning_drift_detected")):
        out["analysis_flags"] = list(out.get("analysis_flags") or []) + ["learning_drift_detected"]
    llm_doc_type = class_decision.llm_proposal or ""
    llm_confidence = float(class_decision.llm_confidence or 0.0)
    type_detect = type_detect or {}
    out["classification_hint"] = final_cls
    out["classification_hint_llm_proposal"] = llm_doc_type or None
    out["classification_source"] = class_decision.source
    out["classification_arbitration_reason"] = arbitration_reason
    out["classification_candidates"] = {
        "heuristic": cls,
        "llm_proposal": llm_doc_type or None,
        "llm_confidence": round(llm_confidence, 3),
        "final": final_cls,
        "reason": arbitration_reason,
        "locked": class_decision.locked,
    }
    if arbitration_flags:
        out["analysis_flags"] = list((out.get("analysis_flags") or [])) + arbitration_flags
    out["language_detected"] = class_decision.language_detected or type_detect.get("language_detected")
    out["language_label"] = class_decision.language_label or type_detect.get("language_label")
    out["doc_type_confidence"] = llm_confidence
    out["doc_type_alternatives"] = list(type_detect.get("alternatives") or [])
    out["doc_type_reasoning_short"] = type_detect.get("reasoning_short")
    out["type_detection_raw"] = type_detect.get("raw")
    typed_extract = _llm_extract_by_doc_type(
        text=text,
        attachment_name=attachment_name,
        doc_type_code=out.get("classification_hint"),
        context={
            "sender_email": sender_email,
            "sender_name": sender_name,
            "subject_hint": subject_hint,
            "body_hint": (body_hint or "")[:600],
        },
    )
    out["typed_extraction"] = FieldEngine.filter_llm_fields(
        strip_party_from_extraction(typed_extract),
        doc_type_code=str(out.get("classification_hint") or ""),
    )
    out["required_missing"] = list(out["typed_extraction"].get("missing_required") or [])
    out["validation_flags"] = list(out["typed_extraction"].get("validation_flags") or [])

    # CEIDG-Override: Bei trade_registration Anhängen Namen aus Dateiname extrahieren
    # und passenden Subunternehmer in der DB suchen → override_entity_kind setzen.
    if (
        db is not None
        and str(out.get("classification_hint") or "").strip() == "trade_registration"
        and attachment_name
    ):
        from app.services.matchers.subscheine_bool import extract_contractor_from_ceidg_filename

        ceidg_override = extract_contractor_from_ceidg_filename(db, attachment_name)
        if ceidg_override:
            out.update(ceidg_override)

    return out


def _attachment_contract(
    att: MailStageAttachment,
    *,
    features: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = dict(features or att.extracted_features or {})
    email_first_cache = dict(payload.get("email_first_cache") or {})
    email_first_doc_terms = dict(email_first_cache.get("doc_type_terms") or {})
    text_original = str(payload.get("invoices_text_original") or att.ocr_text or "").strip()
    text_german = str(payload.get("invoice_text_german") or payload.get("translation_text_de") or "").strip()
    has_text = text_is_usable(
        text_original,
        text_german=text_german,
        file_size_bytes=att.size_bytes,
        mime_type=att.mime_type,
        filename=att.attachment_name,
    )
    term_code = _effective_doc_type_code(email_first_doc_terms.get("code"))
    classification_hint = str(payload.get("classification_hint") or att.extracted_classification or term_code or "").strip()
    stage_code = _effective_doc_type_code(classification_hint)
    invoice_like = bool(
        stage_code in INVOICE_CLASSIFICATIONS
        or any(token in str(att.attachment_name or "").lower() for token in ("rechnung", "invoice", "faktura", "fv"))
    )
    invoice_cached = dict(payload.get("invoice_preview_cached") or {})
    document_cached = dict(payload.get("document_preview_cached") or {})
    invoice_fillable_count = int(invoice_cached.get("fillable_count") or 0)
    invoice_required_missing = list(invoice_cached.get("required_missing") or [])
    invoice_validation_flags = list(invoice_cached.get("validation_flags") or [])
    finalize_complete = bool(invoice_cached.get("finalize_contract_complete"))
    logical_complete_count = int(invoice_cached.get("logical_complete_count") or 0)
    logical_complete_total = int(invoice_cached.get("logical_complete_total") or 0)
    logical_ratio = (
        float(logical_complete_count) / float(logical_complete_total)
        if logical_complete_total > 0
        else 0.0
    )
    text_blob_for_invoice_signal = f"{text_original} {text_german}".lower()
    invoice_text_signal = bool(
        re.search(r"\b(rechnung|invoice|faktura|vat|ust|reverse\s*charge)\b", text_blob_for_invoice_signal, flags=re.I)
    )
    if (
        not invoice_like
        and (
            invoice_fillable_count >= 5
            or logical_complete_total > 0
            or invoice_text_signal
        )
    ):
        invoice_like = True
        quality_signals = ["invoice_signal_from_content"]
    else:
        quality_signals: list[str] = []
    document_fillable_count = int(document_cached.get("fillable_count") or 0)
    classification_ready = bool(classification_hint)
    if (
        classification_ready
        and stage_code in {"other", "other_proof"}
        and invoice_like
    ):
        classification_ready = False
        quality_signals.append("invoice_like_but_other_hint")
    if classification_ready and invoice_like:
        if finalize_complete:
            quality_signals.append("invoice_finalize_complete")
        if invoice_fillable_count >= 8:
            quality_signals.append("invoice_fillable_threshold")
        if logical_complete_total > 0 and logical_ratio >= 0.65:
            quality_signals.append("invoice_logical_ratio_threshold")
        if not (
            finalize_complete
            or invoice_fillable_count >= 8
            or (logical_complete_total > 0 and logical_ratio >= 0.65)
        ):
            quality_signals.append("invoice_quality_too_weak")
        if len(invoice_required_missing) > 10:
            quality_signals.append("invoice_many_required_missing")
    elif classification_ready and not invoice_like:
        if document_fillable_count > 0:
            quality_signals.append("document_fillable_present")
        else:
            quality_signals.append("document_hint_only")
    has_error = any(
        str(flag or "").startswith(prefix)
        for flag in list(payload.get("analysis_flags") or [])
        for prefix in ("analyze_failed:", "vision_error:", "local_ocr_error:")
    ) or str(att.ocr_status or "") == "failed"
    # OCR/Vision is a strict fallback when no usable text was extracted.
    vision_needed = bool(not has_text)
    needs_text_extraction = not has_text
    needs_classification = not classification_ready
    analysis_status = "ready"
    if has_error:
        analysis_status = "error"
    elif att.ocr_status == "processing":
        analysis_status = "processing"
    elif needs_text_extraction or needs_classification:
        analysis_status = "pending"
    return {
        "text_ready": has_text,
        "classification_ready": classification_ready,
        "needs_text_extraction": needs_text_extraction,
        "needs_classification": needs_classification,
        "vision_needed": vision_needed,
        "analysis_status": analysis_status,
        "quality_signals": quality_signals,
        "invoice_like": invoice_like,
        "invoice_fillable_count": invoice_fillable_count,
        "invoice_required_missing_count": len(invoice_required_missing),
        "invoice_validation_flag_count": len(invoice_validation_flags),
        "document_fillable_count": document_fillable_count,
        "email_first_term_code": term_code,
    }


def _merge_pipeline_state(
    *,
    existing: dict[str, Any] | None,
    contract: dict[str, Any],
) -> dict[str, Any]:
    state = dict(existing or {})
    stages = dict(state.get("stages") or {})
    stages["text_extraction"] = {
        "status": "done" if contract.get("text_ready") else "pending",
        "percent": 100 if contract.get("text_ready") else 0,
    }
    stages["classification"] = {
        "status": "done" if contract.get("classification_ready") else "pending",
        "percent": 100 if contract.get("classification_ready") else 0,
    }
    stages["vision"] = {
        "status": "pending" if contract.get("vision_needed") else "skipped",
        "percent": 0 if contract.get("vision_needed") else 100,
    }
    state["stages"] = stages
    state["contract"] = contract
    if contract.get("analysis_status") == "error":
        state["current_step"] = "error"
        state["overall_percent"] = 0
    elif contract.get("needs_text_extraction"):
        state["current_step"] = "text_extraction"
        state["overall_percent"] = 25
    elif contract.get("needs_classification"):
        state["current_step"] = "classification"
        state["overall_percent"] = 70
    else:
        state["current_step"] = "finalize"
        state["overall_percent"] = 100
    return state


def _attachment_analysis_payload(att: MailStageAttachment) -> dict[str, Any]:
    features = att.extracted_features or {}
    typed_extract = features.get("typed_extraction") if isinstance(features.get("typed_extraction"), dict) else {}
    contract = _attachment_contract(att, features=features)
    pipeline_state = _merge_pipeline_state(existing=features.get("pipeline_state"), contract=contract)
    reasons = []
    if att.existing_document_id:
        reasons.append("existing_document_hash_match")
    if att.extracted_classification:
        reasons.append(f"classification_hint:{att.extracted_classification}")
    if att.text_is_empty:
        reasons.append("text_empty")
    return {
        "attachment_id": str(att.id),
        "ocr_status": att.ocr_status,
        "ocr_text": att.ocr_text,
        "translation_text_de": features.get("translation_text_de"),
        "pipeline_state": pipeline_state,
        "classification_hint": att.extracted_classification,
        "confidence": float(features.get("classification_confidence") or (0.99 if att.existing_document_id else 0.35)),
        "reasons": reasons,
        "flags": list(features.get("analysis_flags") or []),
        "required_missing": list(typed_extract.get("missing_required") or []),
        "validation_flags": list(typed_extract.get("validation_flags") or []),
    }


def _mark_attachment_broken(att: MailStageAttachment, *, reason: str) -> None:
    att.ocr_status = "failed"
    features = att.extracted_features or {}
    flags = list(features.get("analysis_flags") or [])
    if reason not in flags:
        flags.append(reason)
    features["analysis_flags"] = flags[-20:]
    att.extracted_features = features


def _repair_missing_attachment_file(db: Session, *, item: MailStageItem, att: MailStageAttachment) -> bool:
    try:
        current = Path(att.storage_path)
        if current.exists():
            return True
        # Priority: if file hash already exists locally in documents, reuse path instead of downloading again.
        local_doc = db.execute(
            select(Document)
            .where(
                Document.content_hash == att.file_hash,
                Document.deleted_at.is_(None),
                Document.file_path.is_not(None),
            )
            .order_by(Document.created_at.desc())
        ).scalars().all()
        for doc in local_doc:
            candidate = Path(str(doc.file_path))
            if candidate.exists():
                att.storage_path = str(candidate)
                att.existing_document_id = str(doc.id)
                att.is_duplicate = True
                features = att.extracted_features or {}
                flags = list(features.get("analysis_flags") or [])
                flags.append("file_reused_from_local_hash")
                features["analysis_flags"] = flags[-20:]
                att.extracted_features = features
                return True
        client = GraphMailClient()
        meta_rows = client.list_attachments(item.mailbox, item.message_id)
        for meta in meta_rows:
            if getattr(meta, "is_inline", False):
                continue
            if getattr(meta, "odata_type", None) and str(meta.odata_type).lower() != "#microsoft.graph.fileattachment":
                continue
            payload = client.download_file_attachment_bytes(item.mailbox, item.message_id, meta.id)
            if _file_hash(payload) != att.file_hash:
                continue
            repaired_path = _store_bytes(item.mailbox, item.message_id, meta.name or att.attachment_name, payload)
            att.storage_path = repaired_path
            features = att.extracted_features or {}
            flags = list(features.get("analysis_flags") or [])
            flags.append("file_repaired_from_graph")
            features["analysis_flags"] = flags[-20:]
            att.extracted_features = features
            return True
    except Exception:
        return False
    return False


def _load_cached_text_payload(
    db: Session,
    *,
    item: MailStageItem,
    att: MailStageAttachment,
) -> tuple[str | None, str | None, str | None]:
    def _accept_cached(txt: str, de: str | None) -> tuple[str | None, str | None] | None:
        if not text_is_usable(
            txt,
            text_german=de,
            file_size_bytes=att.size_bytes,
            mime_type=att.mime_type,
            filename=att.attachment_name,
        ):
            return None
        return txt[:100000], ((de or "")[:100000] or None)

    # 0) Global hash cache (document_ocr_cache).
    hash_key = str(att.file_hash or "").strip()
    if hash_key:
        from app.tools.reclassify.ocr_cache import get_ocr_cache

        cached_row = get_ocr_cache(db, content_hash=hash_key)
        if cached_row is not None:
            cached_text = str(cached_row.text_original or "").strip()
            if cached_text:
                accepted = _accept_cached(cached_text, str(cached_row.text_german or "").strip() or None)
                if accepted:
                    return (*accepted, "ocr_cache_global")

    # 1) Current attachment cached payload.
    own_features = dict(att.extracted_features or {})
    own_text = str(own_features.get("invoices_text_original") or att.ocr_text or "").strip()
    own_de = str(own_features.get("invoice_text_german") or own_features.get("translation_text_de") or "").strip()
    if own_text:
        accepted = _accept_cached(own_text, own_de or None)
        if accepted:
            return (*accepted, "attachment_self")

    # 2) Same message + same file hash (message-id/hash scoped cache).
    same_message_rows = db.execute(
        select(MailStageAttachment)
        .join(MailStageItem, MailStageAttachment.mail_stage_item_id == MailStageItem.id)
        .where(
            MailStageAttachment.deleted_at.is_(None),
            MailStageItem.deleted_at.is_(None),
            MailStageItem.message_id == item.message_id,
            MailStageItem.mailbox == item.mailbox,
            MailStageAttachment.file_hash == att.file_hash,
            MailStageAttachment.id != att.id,
            MailStageAttachment.ocr_status == "done",
        )
        .order_by(MailStageAttachment.updated_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if same_message_rows is not None:
        features = dict(same_message_rows.extracted_features or {})
        txt = str(features.get("invoices_text_original") or same_message_rows.ocr_text or "").strip()
        de = str(features.get("invoice_text_german") or features.get("translation_text_de") or "").strip()
        if txt:
            accepted = _accept_cached(txt, de or None)
            if accepted:
                return (*accepted, "message_hash_cache")

    # 3) Global document hash cache from committed documents.
    doc = db.execute(
        select(Document)
        .where(
            Document.content_hash == att.file_hash,
            Document.deleted_at.is_(None),
        )
        .order_by(Document.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if doc is not None:
        txt = str(doc.ocr_text or "").strip()
        de = str(doc.translation_text_de or "").strip()
        if txt:
            accepted = _accept_cached(txt, de or None)
            if accepted:
                return (*accepted, "document_hash_cache")

    return None, None, None


def _preview_pdf_fingerprint_part(att: MailStageAttachment, features: dict[str, Any] | None = None) -> str:
    payload = dict(features or att.extracted_features or {})
    preview_raw = payload.get("preview_pdf_path")
    preview_path = Path(str(preview_raw)) if preview_raw else preview_pdf_path_for_source(Path(att.storage_path))
    if not preview_path.exists():
        return "preview:missing"
    try:
        st = preview_path.stat()
        return f"preview:{preview_path}:{int(st.st_size)}:{int(st.st_mtime_ns)}"
    except Exception:
        return f"preview:{preview_path}:unknown"


def _analysis_source_fingerprint(att: MailStageAttachment) -> str:
    file_size = -1
    file_mtime_ns = -1
    try:
        p = Path(att.storage_path)
        if p.exists():
            st = p.stat()
            file_size = int(st.st_size)
            file_mtime_ns = int(st.st_mtime_ns)
    except Exception:
        pass
    preview_part = ""
    if is_office_document(mime_type=att.mime_type, filename=att.attachment_name) or is_raster_image_document(
        mime_type=att.mime_type,
        filename=att.attachment_name,
    ):
        preview_part = _preview_pdf_fingerprint_part(att)
    token = "|".join(
        [
            str(att.file_hash or ""),
            str(att.storage_path or ""),
            str(file_size),
            str(file_mtime_ns),
            str(att.existing_document_id or ""),
            preview_part,
        ]
    )
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _invoice_preview_cache_is_stale(
    *,
    cached: dict[str, Any],
    text_original: str | None,
    invoice_like: bool,
) -> bool:
    if not invoice_like:
        return False
    if not cached:
        return True
    prefill = dict(cached.get("prefill") or {})
    fillable = int(cached.get("fillable_count") or 0)
    text = str(text_original or "").strip()
    if len(text) < 80:
        return False
    text_low = text.lower()
    text_has_invoice_nr = bool(
        re.search(r"(?:rechnung\s*nr|invoice\s*(?:no|number)|faktura(?:\s+nr)?)\s*[:#\-]?\s*\S+", text_low, flags=re.I)
    )
    text_has_amount = bool(re.search(r"\d+[.,]\d{2}\s*(?:eur|€|pln|zł)?|\d+\s*€", text_low, flags=re.I))
    cache_missing_core = not any(
        str(prefill.get(key) or "").strip()
        for key in ("invoice_nr", "value_gross_euro", "value_net_euro")
    )
    if text_has_invoice_nr and text_has_amount and cache_missing_core:
        return True
    if fillable < 12 and text_has_amount and len(text) > 400:
        return True
    return False


def _refresh_attachment_preview_cache(
    db: Session,
    *,
    item: MailStageItem,
    att: MailStageAttachment,
) -> None:
    """Rebuild cached prefill after entity or classification edits."""
    features = dict(att.extracted_features or {})
    features.pop("invoice_preview_cached", None)
    features.pop("document_preview_cached", None)
    if str(att.ocr_status or "") != "done":
        att.extracted_features = features
        return
    code = _effective_doc_type_code(
        _attachment_classification_code(att, item)
        or features.get("classification_hint")
        or item.classification_type
        or ""
    )
    try:
        if code in INVOICE_CLASSIFICATIONS:
            invoice_cached, document_cached = _rebuild_invoice_preview_cache(item, att)
            features["invoice_preview_cached"] = invoice_cached
            features["document_preview_cached"] = document_cached
        else:
            from app.services.doc_type_registry import is_subscheine_code, resolve_matcher_code

            route_code = resolve_matcher_code(code) or code
            if is_subscheine_code(code):
                accepted = _attachment_matcher_accepted_fields(
                    item=item,
                    att=att,
                    doc_type_code=route_code,
                    db=db,
                )
                typed = dict(features.get("typed_extraction") or {})
                typed_fields = dict(typed.get("fields") or {}) if isinstance(typed.get("fields"), dict) else {}
                for key, val in accepted.items():
                    if val is not None and key != "cert_type":
                        typed_fields[key] = val
                typed["fields"] = typed_fields
                features["typed_extraction"] = typed
            elif code in _TIMESHEET_HINT_CODES:
                # Persist DB-resolved subtype/lines/worker matches so the preview and
                # Stage-1 list can surface them without a DB session.
                # Normalise legacy codes (timesheet, …) to canonical.
                _ts_canon = CLASSIFICATION_TO_DOC_TYPE.get(code, code)
                if _ts_canon not in {"subcontractor_timesheet", "customer_timesheet", "stundenzettel"}:
                    _ts_canon = "stundenzettel"
                accepted = _attachment_matcher_accepted_fields(
                    item=item,
                    att=att,
                    doc_type_code=_ts_canon,
                    db=db,
                )
                lines = accepted.get("lines") if isinstance(accepted.get("lines"), list) else []
                worker_matches = (
                    accepted.get("worker_matches")
                    if isinstance(accepted.get("worker_matches"), list)
                    else []
                )
                worker_entity_id = accepted.get("worker_entity_id")
                employees = (
                    accepted.get("employees")
                    if isinstance(accepted.get("employees"), list)
                    else []
                )
                # Quality: tisoware multi-employee docs are high-quality if at least
                # one employee was matched with confidence; partial otherwise.
                if employees and worker_entity_id:
                    extraction_quality = "high"
                elif lines and worker_entity_id:
                    extraction_quality = "high"
                elif lines or worker_matches or employees:
                    extraction_quality = "partial"
                else:
                    extraction_quality = "low"
                ts_extraction: dict[str, Any] = {
                    "document_subtype": accepted.get("document_subtype"),
                    "lines": lines,
                    "worker_matches": worker_matches,
                    "worker_entity_id": worker_entity_id,
                    "worker_name": accepted.get("worker_name"),
                    "period_start": accepted.get("period_start"),
                    "period_end": accepted.get("period_end"),
                    "document_group_id": accepted.get("document_group_id"),
                    "page_index": accepted.get("page_index"),
                    "page_count": accepted.get("page_count"),
                    "needs_vision": (not lines) or (not worker_entity_id),
                    "extraction_quality": extraction_quality,
                }
                if employees:
                    ts_extraction["employees"] = employees
                features["timesheet_extraction"] = ts_extraction
            elif code == "purchase_order":
                # Persist DB-resolved direction/numbers/amounts/parties/lines so the
                # order preview + Stage-1 list work without a DB session.
                accepted = _attachment_matcher_accepted_fields(
                    item=item,
                    att=att,
                    doc_type_code=route_code,
                    db=db,
                )
                order_lines = accepted.get("lines") if isinstance(accepted.get("lines"), list) else []
                features["order_extraction"] = {
                    key: accepted.get(key)
                    for key in (
                        "order_number",
                        "project_number",
                        "contract_number",
                        "order_date",
                        "service_period_start",
                        "service_period_end",
                        "value_net_euro",
                        "value_vat_percent",
                        "value_vat_euro",
                        "value_gross_euro",
                        "direction",
                        "sender_type",
                        "sender_reference_id",
                        "mandant_id",
                        "construction_site_id",
                        "auftraggeber_company",
                        "auftraggeber_street",
                        "auftraggeber_hausnr",
                        "auftraggeber_plz",
                        "auftraggeber_city",
                        "auftraggeber_country",
                        "auftragnehmer_company",
                        "auftragnehmer_street",
                        "auftragnehmer_hausnr",
                        "auftragnehmer_plz",
                        "auftragnehmer_city",
                        "auftragnehmer_country",
                    )
                }
                features["order_extraction"]["lines"] = order_lines
            elif code in CONTRACT_DOC_TYPE_CODES:
                # Persist DB-resolved subtype/numbers/parties/signature so the contract
                # preview + Stage-1 list work without a DB session.
                accepted = _attachment_matcher_accepted_fields(
                    item=item,
                    att=att,
                    doc_type_code=route_code,
                    db=db,
                )
                features["contract_extraction"] = {
                    key: accepted.get(key)
                    for key in (
                        "contract_subtype",
                        "contract_number",
                        "project_number",
                        "contract_date",
                        "contract_until",
                        "contract_name",
                        "signature_status",
                        "signature_source",
                        "party_bucket",
                        "value_net_euro",
                        "value_vat_percent",
                        "value_vat_euro",
                        "value_gross_euro",
                        "sender_type",
                        "sender_reference_id",
                        "mandant_id",
                        "auftraggeber_company",
                        "auftraggeber_street",
                        "auftraggeber_hausnr",
                        "auftraggeber_plz",
                        "auftraggeber_city",
                        "auftraggeber_country",
                        "auftragnehmer_company",
                        "auftragnehmer_street",
                        "auftragnehmer_hausnr",
                        "auftragnehmer_plz",
                        "auftragnehmer_city",
                        "auftragnehmer_country",
                    )
                }
                features["contract_extraction"].update(
                    _resolve_contract_hierarchy_hint(db, accepted=accepted)
                )
            # Expose fresh extractions to att so the preview builder reads them.
            att.extracted_features = features
            features["document_preview_cached"] = build_attachment_document_preview(item, att)
    except Exception:
        logger.exception(
            "attachment_preview_rebuild_failed item_id=%s attachment_id=%s",
            item.id,
            att.id,
        )
    att.extracted_features = features


def _rebuild_invoice_preview_cache(
    item: MailStageItem,
    att: MailStageAttachment,
) -> tuple[dict[str, Any], dict[str, Any]]:
    stage_code = _effective_doc_type_code(_attachment_classification_code(att, item))
    if stage_code == "invoice_attachment":
        db_session = object_session(item)
        att_preview = build_attachment_invoice_attachment_preview(item, att, db=db_session)
        document_preview = build_attachment_document_preview(item, att)
        invoice_cached = {
            "prefill": att_preview.get("prefill") or {},
            "field_meta": att_preview.get("field_meta") or {},
            "fillable_fields": att_preview.get("fillable_fields") or [],
            "fillable_count": int(att_preview.get("fillable_count") or 0),
            "fillable_total": int(att_preview.get("fillable_total") or 0),
            "required_missing": list(att_preview.get("required_missing") or []),
            "validation_flags": list(att_preview.get("validation_flags") or []),
            "language_detected": att_preview.get("language_detected"),
            "doc_type_confidence": att_preview.get("doc_type_confidence"),
            "finalize_contract": {},
            "finalize_contract_complete": False,
            "logical_complete_count": 0,
            "logical_complete_total": 0,
            "invoice_duplicate_preview": None,
        }
        document_cached = {
            "prefill": document_preview.get("prefill") or {},
            "fillable_fields": document_preview.get("fillable_fields") or [],
            "fillable_count": int(document_preview.get("fillable_count") or 0),
            "fillable_total": int(document_preview.get("fillable_total") or 0),
            "required_missing": list(document_preview.get("required_missing") or []),
            "validation_flags": list(document_preview.get("validation_flags") or []),
        }
        return invoice_cached, document_cached
    invoice_preview = build_attachment_invoice_preview(item, att, allow_llm_fallback=False)
    document_preview = build_attachment_document_preview(item, att)
    invoice_cached = {
        "prefill": invoice_preview.get("prefill") or {},
        "field_meta": invoice_preview.get("field_meta") or {},
        "fillable_fields": invoice_preview.get("fillable_fields") or [],
        "fillable_count": int(invoice_preview.get("fillable_count") or 0),
        "fillable_total": int(invoice_preview.get("fillable_total") or 0),
        "required_missing": list(invoice_preview.get("required_missing") or []),
        "validation_flags": list(invoice_preview.get("validation_flags") or []),
        "language_detected": invoice_preview.get("language_detected"),
        "doc_type_confidence": invoice_preview.get("doc_type_confidence"),
        "finalize_contract": dict(invoice_preview.get("finalize_contract") or {}),
        "finalize_contract_complete": bool(
            dict(invoice_preview.get("finalize_contract") or {}).get("finalize_contract_complete")
        ),
        "logical_complete_count": int(
            dict(invoice_preview.get("finalize_contract") or {}).get("logical_complete_count") or 0
        ),
        "logical_complete_total": int(
            dict(invoice_preview.get("finalize_contract") or {}).get("logical_complete_total") or 0
        ),
        "invoice_duplicate_preview": invoice_preview.get("invoice_duplicate_preview"),
        "mandant_match": invoice_preview.get("mandant_match"),
        "mandant_contact_id": invoice_preview.get("mandant_contact_id"),
    }
    document_cached = {
        "prefill": document_preview.get("prefill") or {},
        "fillable_fields": document_preview.get("fillable_fields") or [],
        "fillable_count": int(document_preview.get("fillable_count") or 0),
        "fillable_total": int(document_preview.get("fillable_total") or 0),
        "required_missing": list(document_preview.get("required_missing") or []),
        "validation_flags": list(document_preview.get("validation_flags") or []),
    }
    return invoice_cached, document_cached


def _analyze_attachment(
    db: Session,
    *,
    item: MailStageItem,
    att: MailStageAttachment,
    force: bool = False,
    force_vision: bool = False,
    preloaded_text: str | None = None,
    preloaded_translation_de: str | None = None,
    preload_source: str | None = None,
) -> dict[str, Any]:
    existing_features = dict(att.extracted_features or {})
    if isinstance(item.matching_reasons, dict):
        email_first_cache = item.matching_reasons.get("email_first_cache")
        if isinstance(email_first_cache, dict):
            existing_features["email_first_cache"] = dict(email_first_cache)
    source_fingerprint = _analysis_source_fingerprint(att)
    pre_contract = _attachment_contract(att, features=existing_features)
    checkpoint = dict(existing_features.get("analysis_checkpoint") or {})
    # A forced Vision retry must re-run even when the page is already "done".
    effective_force = bool(force or force_vision)
    if (
        not effective_force
        and att.ocr_status == "done"
        and checkpoint.get("source_fingerprint") == source_fingerprint
        and checkpoint.get("result_status") == "done"
        and not bool(pre_contract.get("needs_text_extraction"))
        and not bool(pre_contract.get("needs_classification"))
    ):
        return _attachment_analysis_payload(att)
    if not effective_force and att.ocr_status == "processing":
        return _attachment_analysis_payload(att)
    needs_processing = bool(
        effective_force
        or att.ocr_status in {"queued", "failed"}
        or att.text_is_empty
        or not text_is_usable(
            att.ocr_text,
            file_size_bytes=att.size_bytes,
            mime_type=att.mime_type,
            filename=att.attachment_name,
        )
        or pre_contract.get("needs_text_extraction")
        or pre_contract.get("needs_classification")
    )
    if not needs_processing and att.ocr_status == "done":
        existing_features["analysis_checkpoint"] = {
            "source_fingerprint": source_fingerprint,
            "result_status": "done",
            "updated_at": datetime.now(UTC).isoformat(),
        }
        att.extracted_features = existing_features
        return _attachment_analysis_payload(att)

    att.ocr_status = "processing"
    db.flush()

    flags: list[str] = []
    extracted_text: str | None = None
    translation_text_de: str | None = None
    try:
        # Stage-1 cache first: message/hash and global document hash.
        # A forced Vision retry intentionally ignores cached/preloaded text so the
        # Vision branch runs on the raw page (handwriting that Tesseract missed).
        if force_vision:
            flags.append("force_vision_skip_cache")
        elif preloaded_text and str(preloaded_text).strip():
            if text_is_usable(
                preloaded_text,
                text_german=preloaded_translation_de,
                file_size_bytes=att.size_bytes,
                mime_type=att.mime_type,
                filename=att.attachment_name,
            ):
                extracted_text = str(preloaded_text).strip()[:100000]
                translation_text_de = str(preloaded_translation_de or "").strip()[:100000] or None
                if preload_source:
                    flags.append(f"cache_hit:{preload_source}")
            else:
                flags.append("cache_rejected_unusable_text")
        else:
            cached_text, cached_de, cache_source = _load_cached_text_payload(db, item=item, att=att)
            if cached_text:
                extracted_text = cached_text
                translation_text_de = cached_de
                if cache_source:
                    flags.append(f"cache_hit:{cache_source}")
            elif str(att.ocr_text or "").strip() and not text_is_usable(
                att.ocr_text,
                file_size_bytes=att.size_bytes,
                mime_type=att.mime_type,
                filename=att.attachment_name,
            ):
                flags.append("cache_rejected_unusable_text")

        source_path = Path(att.storage_path)
        if not extracted_text and not source_path.exists():
            repaired = _repair_missing_attachment_file(db, item=item, att=att)
            db.flush()
            if not repaired:
                _mark_attachment_broken(att, reason="file_missing_broken")
                db.flush()
                raise FileNotFoundError("attachment_file_missing")
        if not extracted_text:
            source_path = Path(att.storage_path)
            working_path, office_patch, office_flags = _prepare_office_working_file(
                source_path=source_path,
                attachment_name=att.attachment_name,
                mime_type=att.mime_type,
                existing_features=existing_features,
            )
            flags.extend(office_flags)
            existing_features.update(office_patch)
            image_path, image_patch, image_flags = _prepare_image_working_file(
                source_path=source_path,
                attachment_name=att.attachment_name,
                mime_type=att.mime_type,
                existing_features=existing_features,
            )
            if image_flags:
                flags.extend(image_flags)
                existing_features.update(image_patch)
                if image_path.exists() and image_path.suffix.lower() == ".pdf":
                    working_path = image_path
            payload = working_path.read_bytes() if working_path.exists() else b""
            name_low = (working_path.name if working_path.suffix.lower() == ".pdf" else att.attachment_name or "").lower()
            mime_low = (
                "application/pdf"
                if working_path.suffix.lower() == ".pdf"
                else (att.mime_type or "").lower()
            )
            local_hint_code = _effective_doc_type_code(
                str(existing_features.get("classification_hint") or att.extracted_classification or "").strip()
            )
            contract_invoice_like = bool(pre_contract.get("invoice_like"))
            likely_invoice_doc = (
                any(token in name_low for token in ("rechnung", "invoice", "faktura", "fv"))
                or local_hint_code in INVOICE_CLASSIFICATIONS
                or contract_invoice_like
            )
            if name_low.endswith(".pdf") or "pdf" in mime_low:
                pdf_text = (extract_text_from_pdf_bytes(payload) or "")[:100000]
                if pdf_textlayer_looks_garbled(pdf_text):
                    flags.append("pdf_textlayer_garbage")
                if text_is_usable(
                    pdf_text,
                    file_size_bytes=att.size_bytes or len(payload),
                    mime_type=att.mime_type or mime_low,
                    filename=att.attachment_name or name_low,
                ):
                    extracted_text = pdf_text
                    flags.append("pdf_textlayer_detected")
                    flags.append("vision_skipped_text_present")
                vision_gate = should_run_vision(
                    text_original=extracted_text,
                    text_german=translation_text_de,
                    file_size_bytes=att.size_bytes,
                    mime_type=att.mime_type,
                    filename=att.attachment_name,
                )
                flags.append(f"vision_gate:{vision_gate.reason_code}")
                if vision_gate.should_run_vision or force_vision:
                    scan = run_scan_ocr_fallback(
                        payload,
                        att.attachment_name or "attachment.pdf",
                        contractor_hint=item.prematch_label or item.sender_name,
                        text_original=extracted_text,
                        text_german=translation_text_de,
                        file_size_bytes=att.size_bytes or len(payload),
                        mime_type=att.mime_type or mime_low,
                        force_vision=force_vision,
                    )
                    flags.extend(list(scan.flags or []))
                    if scan.ocr_text:
                        extracted_text = (scan.ocr_text or "")[:100000]
                    if scan.translation_de:
                        translation_text_de = (scan.translation_de or "")[:100000] or None
                    if scan.used_fallback:
                        flags.append("vision_fallback_used")
            elif name_low.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")) or mime_low.startswith("image/"):
                # Raster images should already be converted to PDF via _prepare_image_working_file above.
                if working_path.suffix.lower() == ".pdf":
                    vision_gate = should_run_vision(
                        text_original=extracted_text,
                        text_german=translation_text_de,
                        file_size_bytes=att.size_bytes,
                        mime_type=att.mime_type,
                        filename=att.attachment_name,
                    )
                    flags.append(f"vision_gate:{vision_gate.reason_code}")
                    if vision_gate.should_run_vision:
                        scan = run_scan_ocr_fallback(
                            payload,
                            att.attachment_name or "attachment.pdf",
                            contractor_hint=item.prematch_label or item.sender_name,
                            text_original=extracted_text,
                            text_german=translation_text_de,
                            file_size_bytes=att.size_bytes or len(payload),
                            mime_type=att.mime_type or mime_low,
                        )
                        flags.extend(list(scan.flags or []))
                        if scan.ocr_text:
                            extracted_text = (scan.ocr_text or "")[:100000]
                        if scan.translation_de:
                            translation_text_de = (scan.translation_de or "")[:100000] or None
                        if scan.used_fallback:
                            flags.append("vision_fallback_used")
                else:
                    flags.append("image_convert_missing_pdf_for_vision")
            elif name_low.endswith((".xls", ".xlsx")):
                flags.append("xls_preview_requires_secure_download")
                preview_path = working_path if working_path.exists() else source_path
                try:
                    from app.services.spreadsheet_preview import build_spreadsheet_preview

                    existing_features["spreadsheet_preview"] = build_spreadsheet_preview(Path(preview_path))
                    flags.append("spreadsheet_preview_cached")
                    sheet_rows = (
                        (existing_features.get("spreadsheet_preview") or {}).get("sheets") or [{}]
                    )[0].get("rows") or []
                    if sheet_rows and not (extracted_text or "").strip():
                        extracted_text = "\n".join(
                            "\t".join(str(cell or "") for cell in row) for row in sheet_rows[:50]
                        )[:100000]
                        flags.append("spreadsheet_text_from_cells")
                except Exception as exc:  # noqa: BLE001
                    flags.append(f"spreadsheet_preview_failed:{type(exc).__name__}")
            elif is_office_document(mime_type=att.mime_type, filename=att.attachment_name):
                flags.append("office_convert_pending_or_failed")
            else:
                flags.append("binary_preview_only")

        if extracted_text and extracted_text.strip() and not translation_text_de:
            if _text_is_already_german(extracted_text):
                translation_text_de = extracted_text
            else:
                translation_text_de = translate_to_german(extracted_text)
        extracted_text = sanitize_text_for_db(extracted_text)
        translation_text_de = sanitize_text_for_db(translation_text_de)
        text_is_empty = not text_is_usable(
            extracted_text,
            text_german=translation_text_de,
            file_size_bytes=att.size_bytes,
            mime_type=att.mime_type,
            filename=att.attachment_name,
        )
        learning_proposal = load_learning_proposal(
            db,
            sender_type=item.entity_kind,
            sender_reference_id=item.prematch_entity_id,
            sender_email=item.sender_email,
            text_original=extracted_text,
        )
        features = _extract_attachment_features(
            attachment_name=att.attachment_name,
            ocr_text=extracted_text,
            translation_text_de=translation_text_de,
            sender_email=item.sender_email,
            sender_name=item.sender_name,
            subject_hint=item.subject,
            body_hint=stage_item_mail_body_text(item),
            learning_proposal=learning_proposal,
            db=db,
            entity_kind=item.entity_kind,
            mail_direction=_stage_item_direction(item),
            mail_classification=(
                str(dict(item.matching_reasons or {}).get("mail_classification") or "").strip() or None
            ),
        )
        features.update(
            {
                k: v
                for k, v in existing_features.items()
                if k
                in {
                    "source_file_path",
                    "source_original_filename",
                    "source_mime_type",
                    "preview_pdf_path",
                    "office_convert_status",
                    "office_convert_error",
                }
                and v is not None
            }
        )
        features["translation_text_de"] = translation_text_de
        features["invoices_text_original"] = extracted_text
        features["invoice_text_german"] = translation_text_de
        reuse_cached_llm = bool(
            not force
            and checkpoint.get("source_fingerprint") == source_fingerprint
            and isinstance(existing_features.get("llm_second_pass"), dict)
            and bool((extracted_text or "").strip())
        )
        stage_code_for_llm = _effective_doc_type_code(
            str(features.get("classification_hint") or att.extracted_classification or "").strip()
        )
        needs_invoice_llm = stage_code_for_llm in INVOICE_CLASSIFICATIONS and _invoice_auto_fields_need_llm(features)
        if reuse_cached_llm:
            features["llm_second_pass"] = dict(existing_features.get("llm_second_pass") or {})
        elif needs_invoice_llm:
            features["llm_second_pass"] = _llm_invoice_second_pass(translation_text_de or extracted_text or "", att.attachment_name)
        else:
            features["llm_second_pass"] = {"fields": {}, "confidence": {}, "missing_required": [], "validation_flags": []}
        features["classification_confidence"] = 0.99 if att.existing_document_id else (0.72 if features.get("classification_hint") else 0.35)
        merged_flags: list[str] = []
        for marker in list(features.get("analysis_flags") or []) + flags + (["text_empty"] if text_is_empty else []):
            token = str(marker or "").strip()
            if token and token not in merged_flags:
                merged_flags.append(token)
        features["analysis_flags"] = merged_flags[-20:]
        features["ocr_engine"] = resolve_attachment_ocr_engine(merged_flags)
        features["analysis_checkpoint"] = {
            "source_fingerprint": source_fingerprint,
            "result_status": "done",
            "updated_at": datetime.now(UTC).isoformat(),
        }

        att.ocr_text = extracted_text or None
        att.text_is_empty = text_is_empty
        att.extracted_features = features
        att.extracted_classification = features.get("classification_hint")
        _refresh_attachment_classification_from_signals(
            item,
            att,
            mail_direction=_stage_item_direction(item),
        )
        features = dict(att.extracted_features or {})
        att.extracted_classification = features.get("classification_hint") or att.extracted_classification
        vision_failed = any(
            str(flag or "").startswith(prefix)
            for flag in merged_flags
            for prefix in ("vision_error:", "local_ocr_error:", "scan_ocr_error:")
        )
        att.ocr_status = "done" if not text_is_empty else ("failed" if vision_failed else "queued")
        if vision_failed and item.run_id:
            _maybe_set_run_ocr_quota_alert(
                run_id=item.run_id,
                mailbox=item.mailbox,
                flags=merged_flags,
                attachment_id=str(att.id),
            )
        hash_key = str(att.file_hash or "").strip()
        local_ocr_success = any(str(f) == "local_ocr_success" for f in merged_flags)
        vision_ocr_success = any(
            str(f) in {"vision_fallback_used", "force_vision_override"}
            or str(f).startswith("vision_attempted")
            for f in merged_flags
        )
        if not text_is_empty and hash_key and (local_ocr_success or vision_ocr_success):
            from app.tools.reclassify.ocr_cache import upsert_ocr_cache

            upsert_ocr_cache(
                db,
                content_hash=hash_key,
                text_original=extracted_text,
                text_german=translation_text_de,
                source="vision" if vision_ocr_success and not local_ocr_success else "tesseract",
                flags=merged_flags,
                file_name=att.attachment_name,
                mime_type=att.mime_type,
            )
        stage_code = _effective_doc_type_code(
            str(features.get("classification_hint") or att.extracted_classification or "").strip()
        )
        invoice_attachment_code = stage_code == "invoice_attachment"
        invoice_like = stage_code in INVOICE_CLASSIFICATIONS or invoice_attachment_code
        cached_invoice = dict(existing_features.get("invoice_preview_cached") or {})
        reuse_invoice_cache = bool(
            invoice_like
            and reuse_cached_llm
            and cached_invoice
            and not _invoice_preview_cache_is_stale(
                cached=cached_invoice,
                text_original=extracted_text,
                invoice_like=invoice_like,
            )
        )
        if reuse_invoice_cache:
            features["invoice_preview_cached"] = dict(cached_invoice)
            features["document_preview_cached"] = dict(existing_features.get("document_preview_cached") or {})
        elif invoice_like:
            invoice_cached, document_cached = _rebuild_invoice_preview_cache(item, att)
            features["invoice_preview_cached"] = invoice_cached
            features["document_preview_cached"] = document_cached
        else:
            features.pop("invoice_preview_cached", None)
            # Persist DB-resolved extraction so the preview builder can read it.
            if stage_code == "purchase_order":
                from app.services.doc_type_registry import resolve_matcher_code

                _route_code = resolve_matcher_code(stage_code) or stage_code
                _accepted = _attachment_matcher_accepted_fields(
                    item=item, att=att, doc_type_code=_route_code, db=db
                )
                _order_lines = (
                    _accepted.get("lines") if isinstance(_accepted.get("lines"), list) else []
                )
                features["order_extraction"] = {
                    key: _accepted.get(key)
                    for key in (
                        "order_number",
                        "project_number",
                        "contract_number",
                        "order_date",
                        "service_period_start",
                        "service_period_end",
                        "value_net_euro",
                        "value_vat_percent",
                        "value_vat_euro",
                        "value_gross_euro",
                        "direction",
                        "sender_type",
                        "sender_reference_id",
                        "mandant_id",
                        "construction_site_id",
                        "auftraggeber_company",
                        "auftraggeber_street",
                        "auftraggeber_hausnr",
                        "auftraggeber_plz",
                        "auftraggeber_city",
                        "auftraggeber_country",
                        "auftragnehmer_company",
                        "auftragnehmer_street",
                        "auftragnehmer_hausnr",
                        "auftragnehmer_plz",
                        "auftragnehmer_city",
                        "auftragnehmer_country",
                    )
                }
                features["order_extraction"]["lines"] = _order_lines
                att.extracted_features = features
            elif stage_code in CONTRACT_DOC_TYPE_CODES:
                from app.services.doc_type_registry import resolve_matcher_code

                _route_code = resolve_matcher_code(stage_code) or stage_code
                _accepted = _attachment_matcher_accepted_fields(
                    item=item, att=att, doc_type_code=_route_code, db=db
                )
                features["contract_extraction"] = {
                    key: _accepted.get(key)
                    for key in (
                        "contract_subtype",
                        "contract_number",
                        "project_number",
                        "contract_date",
                        "contract_until",
                        "contract_name",
                        "signature_status",
                        "signature_source",
                        "party_bucket",
                        "value_net_euro",
                        "value_vat_percent",
                        "value_vat_euro",
                        "value_gross_euro",
                        "sender_type",
                        "sender_reference_id",
                        "mandant_id",
                        "auftraggeber_company",
                        "auftraggeber_street",
                        "auftraggeber_hausnr",
                        "auftraggeber_plz",
                        "auftraggeber_city",
                        "auftraggeber_country",
                        "auftragnehmer_company",
                        "auftragnehmer_street",
                        "auftragnehmer_hausnr",
                        "auftragnehmer_plz",
                        "auftragnehmer_city",
                        "auftragnehmer_country",
                    )
                }
                features["contract_extraction"].update(
                    _resolve_contract_hierarchy_hint(db, accepted=_accepted)
                )
                att.extracted_features = features
            document_preview = build_attachment_document_preview(item, att)
            features["document_preview_cached"] = {
                "prefill": document_preview.get("prefill") or {},
                "fillable_fields": document_preview.get("fillable_fields") or [],
                "fillable_count": int(document_preview.get("fillable_count") or 0),
                "fillable_total": int(document_preview.get("fillable_total") or 0),
                "required_missing": list(document_preview.get("required_missing") or []),
                "validation_flags": list(document_preview.get("validation_flags") or []),
            }
        contract = _attachment_contract(att, features=features)
        features["pipeline_state"] = _merge_pipeline_state(existing=features.get("pipeline_state"), contract=contract)
        att.extracted_features = features
        db.flush()
        _recompute_item_classification_aggregate(db, item)
        return _attachment_analysis_payload(att)
    except Exception as exc:  # noqa: BLE001
        reason = sanitize_text_for_db(str(exc)[:120]) or "unknown"
        _mark_attachment_broken(att, reason=f"analyze_failed:{reason}")
        features = dict(att.extracted_features or {})
        features["analysis_checkpoint"] = {
            "source_fingerprint": source_fingerprint,
            "result_status": "failed",
            "updated_at": datetime.now(UTC).isoformat(),
        }
        att.extracted_features = features
        db.flush()
        raise


def _item_attachments_enrichment_complete(db: Session, *, item: MailStageItem) -> bool:
    rows = list_stage_attachments(db, item_id=item.id)
    if not rows:
        return True
    for att in rows:
        if str(att.ocr_status or "") != "done":
            return False
        features = dict(att.extracted_features or {})
        checkpoint = dict(features.get("analysis_checkpoint") or {})
        source_fingerprint = _analysis_source_fingerprint(att)
        pre_contract = _attachment_contract(att, features=features)
        if checkpoint.get("source_fingerprint") != source_fingerprint:
            return False
        if checkpoint.get("result_status") != "done":
            return False
        if bool(pre_contract.get("needs_text_extraction")) or bool(pre_contract.get("needs_classification")):
            return False
    return True


def _enrichment_stats_from_item(db: Session, *, item: MailStageItem) -> dict[str, int]:
    rows = list_stage_attachments(db, item_id=item.id)
    counts = _attachment_ocr_counters(db, item_id=item.id)
    text_ready = sum(1 for att in rows if str(att.ocr_text or "").strip())
    pending_without_text = sum(
        1
        for att in rows
        if str(att.ocr_status or "") in {"queued", "processing", "failed"}
        and not str(att.ocr_text or "").strip()
    )
    return {
        "processed": 0,
        "failed": 0,
        "total": counts["total"],
        "done": counts["done"],
        "queued": counts["queued"],
        "processing": counts["processing"],
        "failed_count": counts["failed"],
        "text_ready": int(text_ready),
        "pending_without_text": int(pending_without_text),
        "ready": counts["ready"],
    }


def _run_item_attachment_enrichment(
    db: Session,
    *,
    item: MailStageItem,
    force: bool,
) -> dict[str, int]:
    rows = list_stage_attachments(db, item_id=item.id)
    processed = 0
    failed = 0
    for att in rows:
        try:
            _analyze_attachment(db, item=item, att=att, force=force)
            processed += 1
        except Exception:
            failed += 1
    try:
        _auto_vision_timesheet_pages(db, item)
    except Exception:
        logger.exception("auto_vision_timesheet_pass_failed item_id=%s", item.id)
    _recompute_item_matching(db, item)
    db.flush()
    counts = _attachment_ocr_counters(db, item_id=item.id)
    text_ready = sum(1 for att in rows if str(att.ocr_text or "").strip())
    pending_without_text = sum(
        1
        for att in rows
        if str(att.ocr_status or "") in {"queued", "processing", "failed"}
        and not str(att.ocr_text or "").strip()
    )
    return {
        "processed": processed,
        "failed": failed,
        "total": counts["total"],
        "done": counts["done"],
        "queued": counts["queued"],
        "processing": counts["processing"],
        "failed_count": counts["failed"],
        "text_ready": int(text_ready),
        "pending_without_text": int(pending_without_text),
        "ready": counts["ready"],
    }


# Per-mail cap on targeted handwriting Vision retries (cost control).
_TIMESHEET_VISION_BUDGET_PER_MAIL = 4

# For Tisoware full-OCR: read up to this many pages (covers the largest known bundles).
_TISOWARE_MAX_PAGES = 60
_TISOWARE_MAX_CHARS = 120000


def _run_tisoware_full_ocr(db: Session, att: MailStageAttachment) -> bool:
    """Run an uncapped Tesseract pass for a Tisoware monthly overview PDF.

    Reads the full PDF (up to ``_TISOWARE_MAX_PAGES`` pages), replaces the
    previously capped OCR text, and marks the attachment so Vision retry never
    fires on it.  Returns True if new text was produced.
    """
    from app.services.local_ocr import run_local_tesseract_ocr

    storage_path = Path(str(att.storage_path or ""))
    if not storage_path.exists():
        logger.warning("tisoware_full_ocr: storage_path missing att_id=%s path=%s", att.id, storage_path)
        return False

    payload = storage_path.read_bytes()
    if not payload:
        return False

    local = run_local_tesseract_ocr(
        payload,
        att.attachment_name or storage_path.name,
        max_pages=_TISOWARE_MAX_PAGES,
        max_chars=_TISOWARE_MAX_CHARS,
    )
    if local.error or not local.text.strip():
        logger.warning(
            "tisoware_full_ocr: tesseract failed att_id=%s error=%s",
            att.id,
            local.error,
        )
        return False

    full_text = local.text.strip()
    att.ocr_text = full_text
    att.text_is_empty = False
    features = dict(att.extracted_features or {})
    features["invoices_text_original"] = full_text
    # Tisoware text is already German — reuse original as German to avoid lossy summarization.
    features["invoice_text_german"] = full_text
    features["tisoware_full_ocr_done"] = True
    features["tisoware_full_ocr_pages"] = local.page_count
    features["tisoware_vision_attempted"] = True  # prevent Vision retry
    att.extracted_features = features
    logger.info(
        "tisoware_full_ocr: done att_id=%s pages=%s chars=%s",
        att.id,
        local.page_count,
        len(full_text),
    )
    return True


def _auto_vision_timesheet_pages(db: Session, item: MailStageItem) -> int:
    """Targeted, budget-capped GPT-Vision retry for timesheet pages.

    Only fires for timesheet attachments where Tesseract left no usable hours/worker
    data (handwriting). Printed pages with extracted rows never trigger. No-op when
    Vision is not configured.
    """
    from app.core.config import get_settings
    from app.services.matchers import timesheet_subtype
    from app.services.matchers.timesheet_lines_extract import (
        collect_worker_names,
        extract_lines_from_text,
    )

    settings = get_settings()
    if not (settings.vision_ocr_enabled or settings.openai_api_key):
        return 0

    used = 0
    for att in list_stage_attachments(db, item_id=item.id):
        if used >= _TIMESHEET_VISION_BUDGET_PER_MAIL:
            break
        feats = dict(att.extracted_features or {})
        if feats.get("timesheet_bundle_parent") or feats.get("timesheet_vision_attempted"):
            continue
        if bool(getattr(att, "exclude_from_commit", False)):
            continue
        name_low = str(att.attachment_name or "").lower()
        mime_low = str(att.mime_type or "").lower()
        if not (name_low.endswith(".pdf") or "pdf" in mime_low):
            continue

        text = str(att.ocr_text or feats.get("invoices_text_original") or "")
        subtype_result = timesheet_subtype.detect_subtype(
            text,
            mime_type=att.mime_type,
            source_folder=item.source_folder_name or item.source_folder_path,
            db=db,
        )
        hint = str(att.extracted_classification or feats.get("classification_hint") or "").lower()
        is_timesheet = (
            bool(subtype_result.subtype)
            or hint in _TIMESHEET_HINT_CODES
            or bool(feats.get("timesheet_split_child"))
        )
        if subtype_result.is_invoice_attachment_collision or not is_timesheet:
            continue

        # --- Tisoware: full Tesseract pass instead of Vision (machine-printed) ---
        if subtype_result.subtype == "tisoware" and not feats.get("tisoware_full_ocr_done"):
            try:
                changed = _run_tisoware_full_ocr(db, att)
                if changed:
                    used += 1
                    # Immediately populate timesheet_extraction cache so the
                    # Stage-1 preview does not have to wait for the next
                    # display request (avoids stale/empty lines in the form).
                    try:
                        refreshed_for_cache = db.get(MailStageAttachment, att.id)
                        if refreshed_for_cache is not None:
                            _refresh_attachment_preview_cache(db, item=item, att=refreshed_for_cache)
                    except Exception:
                        logger.exception(
                            "tisoware_post_ocr_cache_refresh_failed item_id=%s att_id=%s",
                            item.id,
                            att.id,
                        )
            except Exception:
                logger.exception(
                    "tisoware_full_ocr_failed item_id=%s attachment_id=%s", item.id, att.id
                )
            # always mark attempted so we do not loop
            refreshed = db.get(MailStageAttachment, att.id)
            if refreshed is not None:
                marked = dict(refreshed.extracted_features or {})
                marked["tisoware_vision_attempted"] = True
                refreshed.extracted_features = marked
            continue  # skip Vision retry for Tisoware

        missing = (
            bool(att.text_is_empty)
            or not extract_lines_from_text(text)
            or not collect_worker_names(text)
        )
        if not missing:
            continue

        try:
            _analyze_attachment(db, item=item, att=att, force_vision=True)
            used += 1
        except Exception:
            logger.exception(
                "auto_vision_timesheet_failed item_id=%s attachment_id=%s", item.id, att.id
            )
        refreshed = db.get(MailStageAttachment, att.id)
        if refreshed is not None:
            marked = dict(refreshed.extracted_features or {})
            marked["timesheet_vision_attempted"] = True
            refreshed.extracted_features = marked

    if used:
        db.flush()
    return used


def analyze_pending_attachments_for_item(
    db: Session,
    *,
    item_id: UUID,
    max_attachments: int = 3,
) -> int:
    """Best-effort analyze for queued/failed attachments when UI lists attachments."""
    if not _ATTACHMENT_ANALYSIS_LOCK.acquire(blocking=False):
        return 0
    processed = 0
    try:
        item = db.get(MailStageItem, item_id)
        if not item or item.deleted_at is not None:
            return 0
        rows = list_stage_attachments(db, item_id=item_id)
        for att in rows:
            if processed >= max(1, max_attachments):
                break
            if str(att.ocr_status or "") not in {"queued", "failed"}:
                continue
            if str(att.ocr_text or "").strip() and not att.text_is_empty:
                continue
            try:
                _analyze_attachment(db, item=item, att=att, force=False)
                processed += 1
            except Exception:
                logger.exception(
                    "analyze_pending_attachment_failed item_id=%s attachment_id=%s",
                    item.id,
                    att.id,
                )
        if processed:
            _recompute_item_matching(db, item)
            db.commit()
        return processed
    finally:
        _ATTACHMENT_ANALYSIS_LOCK.release()


def prefill_stage_attachment(
    db: Session,
    *,
    attachment_id: UUID,
    document_type_code: str,
    entity_kind: str | None = None,
    prematch_entity_id: UUID | None = None,
    prematch_label: str | None = None,
    prematch_contact_id: str | None = None,
    mail_classification: str | None = None,
    user_fields: dict[str, Any] | None = None,
    force_refresh: bool = False,
) -> dict[str, Any]:
    del force_refresh
    from app.services.document_preview_engine import DocumentPreviewRequest, preview_result_to_stage_response, run_document_preview

    result = run_document_preview(
        db,
        DocumentPreviewRequest(
            scope="stage-attachment",
            target_id=attachment_id,
            document_type_code=document_type_code,
            entity_kind=entity_kind,
            prematch_entity_id=str(prematch_entity_id) if prematch_entity_id else None,
            prematch_label=prematch_label,
            prematch_contact_id=prematch_contact_id,
            mail_classification=mail_classification,
            user_fields=dict(user_fields or {}),
            allow_llm_fallback=False,
        ),
    )
    return preview_result_to_stage_response(attachment_id, result)


def analyze_stage_attachment(
    db: Session,
    *,
    attachment_id: UUID,
    force: bool = False,
    force_vision: bool = False,
) -> dict[str, Any]:
    if not _ATTACHMENT_ANALYSIS_LOCK.acquire(blocking=False):
        raise ValueError("analysis_lock_busy")
    try:
        att = db.get(MailStageAttachment, attachment_id)
        if not att or att.deleted_at is not None:
            raise ValueError("Attachment not found")
        item = db.get(MailStageItem, att.mail_stage_item_id)
        if not item or item.deleted_at is not None:
            raise ValueError("Stage item not found")
        payload = _analyze_attachment(db, item=item, att=att, force=force, force_vision=force_vision)
        db.commit()
        return payload
    finally:
        _ATTACHMENT_ANALYSIS_LOCK.release()


def run_bulk_reclassification(
    db: Session,
    *,
    limit: int = 300,
    only_staged: bool = True,
    full_scan: bool = True,
) -> dict[str, Any]:
    if not _ATTACHMENT_ANALYSIS_LOCK.acquire(blocking=False):
        raise ValueError("analysis_lock_busy")
    try:
        started_at = datetime.now(UTC)
        stmt = (
        select(MailStageAttachment, MailStageItem)
        .join(MailStageItem, MailStageAttachment.mail_stage_item_id == MailStageItem.id)
        .where(
            MailStageAttachment.deleted_at.is_(None),
            MailStageItem.deleted_at.is_(None),
        )
        .order_by(MailStageAttachment.created_at.asc())
        .limit(max(1, min(limit, 1000)))
    )
        if not full_scan:
            stmt = stmt.where(
            or_(
                MailStageAttachment.ocr_status.in_(["queued", "failed"]),
                MailStageAttachment.ocr_text.is_(None),
                MailStageAttachment.text_is_empty.is_(True),
            )
            )
        if only_staged:
            stmt = stmt.where(MailStageItem.processing_state == "staged")
        rows = db.execute(stmt).all()
        processed = 0
        failed = 0
        failed_attachment_ids: list[str] = []
        chunk_size = 25
        chunk_processed = 0
        for att, item in rows:
            try:
                # Reclassification should be linear/cache-based. Never force OCR when text is already available.
                _analyze_attachment(db, item=item, att=att, force=False)
                processed += 1
                chunk_processed += 1
            except Exception:
                failed += 1
                failed_attachment_ids.append(str(att.id))
            if chunk_processed >= chunk_size:
                db.commit()
                chunk_processed = 0
        if full_scan:
            touched_item_ids = {item.id for _, item in rows}
            for item_id in touched_item_ids:
                item = db.get(MailStageItem, item_id)
                if item is None or item.deleted_at is not None:
                    continue
                _recompute_item_matching(db, item)
                chunk_processed += 1
                if chunk_processed >= chunk_size:
                    db.commit()
                    chunk_processed = 0
        db.commit()

        remaining_stmt = (
        select(func.count(MailStageAttachment.id))
        .join(MailStageItem, MailStageAttachment.mail_stage_item_id == MailStageItem.id)
        .where(
            MailStageAttachment.deleted_at.is_(None),
            MailStageItem.deleted_at.is_(None),
            or_(
                MailStageAttachment.ocr_status.in_(["queued", "failed"]),
                MailStageAttachment.ocr_text.is_(None),
                MailStageAttachment.text_is_empty.is_(True),
            ),
        )
        )
        if only_staged:
            remaining_stmt = remaining_stmt.where(MailStageItem.processing_state == "staged")
        remaining = int(db.execute(remaining_stmt).scalar_one() or 0)
        elapsed_ms = int((datetime.now(UTC) - started_at).total_seconds() * 1000)
        return {
            "ok": True,
            "processed": processed,
            "failed": failed,
            "remaining": remaining,
            "failed_attachment_ids": failed_attachment_ids[:100],
            "telemetry": {
                "rows_scanned": len(rows),
                "chunk_size": chunk_size,
                "elapsed_ms": elapsed_ms,
                "full_scan": bool(full_scan),
                "only_staged": bool(only_staged),
            },
        }
    finally:
        _ATTACHMENT_ANALYSIS_LOCK.release()


def soft_reset_stage_items(
    db: Session,
    *,
    include_archived: bool = True,
    requeue_ocr_failed: bool = True,
) -> dict[str, Any]:
    item_stmt = select(MailStageItem).where(MailStageItem.deleted_at.is_(None))
    if include_archived:
        item_stmt = item_stmt.where(MailStageItem.processing_state.in_(["staged", "matched_confirmed", "committed"]))
    else:
        item_stmt = item_stmt.where(MailStageItem.processing_state == "staged")
    rows = db.execute(item_stmt).scalars().all()
    reset_items = 0
    requeued_attachments = 0
    broken_attachments = 0
    for item in rows:
        item.processing_state = "staged"
        item.committed_at = None
        item.matching_status = "needs_review"
        item.matching_score = None
        item.matching_quality = None
        item.matching_reasons = {"reasons": ["soft_reset_recompute_pending"]}
        reset_items += 1
        attachments = list_stage_attachments(db, item.id)
        for att in attachments:
            file_ok = Path(att.storage_path).exists()
            if not file_ok:
                repaired = _repair_missing_attachment_file(db, item=item, att=att)
                file_ok = repaired
                if not file_ok:
                    _mark_attachment_broken(att, reason="file_missing_broken")
                    broken_attachments += 1
            if requeue_ocr_failed and (att.ocr_status in {"failed", "processing"} or not file_ok):
                att.ocr_status = "queued"
                requeued_attachments += 1
    db.commit()
    return {
        "ok": True,
        "reset_items": reset_items,
        "requeued_attachments": requeued_attachments,
        "broken_attachments": broken_attachments,
    }


def build_stage_tracking(db: Session) -> dict[str, Any]:
    total_stage = int(
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "staged",
            )
        ).scalar_one()
        or 0
    )
    total_archived = int(
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state.in_(["matched_confirmed", "committed"]),
            )
        ).scalar_one()
        or 0
    )
    ocr_failed = int(
        db.execute(
            select(func.count(MailStageAttachment.id)).where(
                MailStageAttachment.deleted_at.is_(None),
                MailStageAttachment.ocr_status == "failed",
            )
        ).scalar_one()
        or 0
    )
    failed_flag_rows: list[list[str]] = []
    failed_sample_ids: list[str] = []
    if ocr_failed > 0:
        failed_rows = db.execute(
            select(MailStageAttachment.id, MailStageAttachment.extracted_features).where(
                MailStageAttachment.deleted_at.is_(None),
                MailStageAttachment.ocr_status == "failed",
            )
            .limit(500)
        ).all()
        for att_id, features in failed_rows:
            feats = features if isinstance(features, dict) else {}
            flags = [str(x) for x in list(feats.get("analysis_flags") or [])]
            failed_flag_rows.append(flags)
            if len(failed_sample_ids) < 5:
                bucket = classify_ocr_failure_bucket(flags)
                if bucket in {"vision_quota_429", "local_ocr_error", "vision_api_error"}:
                    failed_sample_ids.append(str(att_id))
    ocr_failure_breakdown = build_ocr_failure_breakdown(failed_flag_rows)
    openai_live_status = probe_openai_live_status()
    ocr_alert = build_ocr_alert(
        ocr_failure_breakdown,
        sample_attachment_ids=failed_sample_ids,
        live_openai=openai_live_status,
    )
    from app.core.config import get_settings

    settings = get_settings()
    ocr_policy = {
        "local_ocr_enabled": bool(settings.local_ocr_enabled),
        "vision_ocr_enabled": bool(settings.vision_ocr_enabled),
        "openai_translation_enabled": bool(settings.openai_translation_enabled),
        "local_ocr_langs": str(settings.local_ocr_langs or ""),
    }
    ocr_engine_breakdown: dict[str, int] = defaultdict(int)
    engine_rows = db.execute(
        select(MailStageAttachment.extracted_features).where(
            MailStageAttachment.deleted_at.is_(None),
            MailStageAttachment.ocr_status.in_(["done", "failed", "processing"]),
        ).limit(3000)
    ).scalars().all()
    for features in engine_rows:
        feats = features if isinstance(features, dict) else {}
        flags = [str(x) for x in list(feats.get("analysis_flags") or [])]
        engine = str(feats.get("ocr_engine") or resolve_attachment_ocr_engine(flags) or "none")
        ocr_engine_breakdown[engine] += 1
    missing_files = 0
    broken_samples: list[str] = []
    rows = db.execute(
        select(MailStageAttachment.id, MailStageAttachment.storage_path)
        .where(MailStageAttachment.deleted_at.is_(None))
        .limit(1500)
    ).all()
    for att_id, storage_path in rows:
        if not storage_path or Path(str(storage_path)).exists():
            continue
        missing_files += 1
        if len(broken_samples) < 20:
            broken_samples.append(str(att_id))
    running_runs_rows = list_running_runs(db)
    stale_running_runs = 0
    for run in running_runs_rows:
        is_stale, _ = _run_stale_info(run, stale_after_seconds=RUN_STALE_AFTER_SECONDS_DEFAULT)
        if is_stale:
            stale_running_runs += 1

    matching_checks = {key: 0 for key in MATCHING_CHECK_KEYS}
    matching_rows = db.execute(
        select(MailStageItem.matching_reasons).where(
            MailStageItem.deleted_at.is_(None),
            MailStageItem.processing_state == "staged",
        )
    ).scalars().all()
    for reasons in matching_rows:
        if not isinstance(reasons, dict):
            continue
        reason_list = reasons.get("reasons")
        if not isinstance(reason_list, list):
            continue
        for raw_reason in reason_list:
            reason = str(raw_reason or "")
            for key in MATCHING_CHECK_KEYS:
                if reason.startswith(key):
                    matching_checks[key] += 1
    return {
        "total_stage": total_stage,
        "total_archived": total_archived,
        "ocr_failed": ocr_failed,
        "ocr_failure_breakdown": ocr_failure_breakdown,
        "ocr_alert": ocr_alert,
        "openai_live_status": openai_live_status,
        "ocr_policy": ocr_policy,
        "ocr_engine_breakdown": dict(ocr_engine_breakdown),
        "missing_files": missing_files,
        "running_runs": len(running_runs_rows),
        "stale_running_runs": stale_running_runs,
        "running_run_ids": [str(r.id) for r in running_runs_rows],
        "matching_checks": matching_checks,
        "broken_attachment_ids_sample": broken_samples,
    }


def get_timesheet_domain_concept() -> dict[str, Any]:
    return {
        "domain_table_proposal": "documents_timesheets",
        "scope": "stundenzettel getrennt von rechnungen/vertraegen",
        "core_fields": [
            "document_id",
            "timesheet_type",
            "owner_kind",
            "owner_id",
            "work_period_from",
            "work_period_to",
            "hours_total",
            "status",
            "source_kind",
            "validation_flags",
        ],
        "status_flow": ["imported", "ocr_done", "validated", "approved", "handover_billing"],
        "xls_strategy": {
            "ingest": "secure_download_with_parsing_worker",
            "preview": "read_only_first_rows",
            "fallback": "download_only_if_preview_fails",
        },
    }


def _build_message_text(item: MailStageItem, attachments: list[MailStageAttachment]) -> str | None:
    parts: list[str] = []
    mail_body = stage_item_mail_body_text(item)
    if mail_body:
        parts.append(mail_body)
    elif item.body_preview:
        parts.append(str(item.body_preview).strip())
    if item.signature_text:
        sig = str(item.signature_text).strip()
        blob = parts[0] if parts else ""
        if sig and sig not in blob:
            parts.append(sig)
    attachment_texts = [str(a.ocr_text).strip() for a in attachments if a.ocr_text and str(a.ocr_text).strip()]
    if attachment_texts:
        parts.append("\n\n--- attachment OCR/text ---\n\n".join(attachment_texts))
    merged = "\n\n".join([p for p in parts if p])
    return merged or None


def _load_invoice_db_prefill(db: Session, *, item: MailStageItem) -> dict[str, Any]:
    from app.services.matchers.invoice_bool import resolve_subcontractor_contractor_id

    sender_type = (
        "lieferant"
        if item.entity_kind == "lieferant"
        else ("mandant" if item.entity_kind == "mandant" else ("kunde" if item.entity_kind == "kunde" else "subunternehmer"))
    )
    sender_reference_id = (
        item.prematch_entity_id
        if item.prematch_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", item.prematch_entity_id)
        else None
    )
    if not sender_reference_id:
        return {}
    lookup_id = sender_reference_id
    if sender_type == "subunternehmer":
        contractor_id = resolve_subcontractor_contractor_id(
            db, entity_kind=item.entity_kind, entity_id=sender_reference_id
        )
        if contractor_id is not None:
            lookup_id = str(contractor_id)
    row = db.execute(
        select(DocumentInvoice)
        .where(
            DocumentInvoice.deleted_at.is_(None),
            DocumentInvoice.sender_type == sender_type,
            DocumentInvoice.sender_reference_id == lookup_id,
        )
        .order_by(DocumentInvoice.updated_at.desc(), DocumentInvoice.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        return {}
    return {
        "sender_name": row.sender_name,
        "sender_firstname": row.sender_firstname,
        "sender_company": row.sender_company,
        "sender_street": row.sender_street,
        "sender_hausnr": row.sender_hausnr,
        "sender_plz": row.sender_plz,
        "sender_city": row.sender_city,
        "sender_country": row.sender_country,
        "sender_email": row.sender_email,
    }


def _build_takeover_suggestion(db: Session, item: MailStageItem, attachments: list[MailStageAttachment]) -> dict[str, Any]:
    from app.services.matchers.invoice_bool import load_entity_master_prefill, resolve_subcontractor_contractor_id

    message_text = _build_message_text(item, attachments) or ""
    contact = _extract_contact_fields_from_text(message_text, fallback_email=item.sender_email)
    db_prefill = _load_invoice_db_prefill(db, item=item)
    batch_forward = _is_batch_invoice_forward_item(item)
    contractor_id = None if batch_forward else resolve_subcontractor_contractor_id(
        db, entity_kind=item.entity_kind, entity_id=item.prematch_entity_id
    )
    entity_master: dict[str, Any] = {}
    if contractor_id is not None:
        entity_master = load_entity_master_prefill(
            db,
            entity_kind="subunternehmer",
            entity_id=str(contractor_id),
            sender_email=item.sender_email,
        )
    elif str(item.entity_kind or "").strip() == "lieferant" and item.prematch_entity_id:
        entity_master = load_entity_master_prefill(
            db,
            entity_kind="lieferant",
            entity_id=str(item.prematch_entity_id),
            sender_email=item.sender_email,
        )
    sender_name_raw = (item.sender_name or "").strip() or (item.prematch_label or "").strip() or None
    contact_email = str(contact.get("email") or item.sender_email or "").strip() or None
    last_name, first_name = _split_person_name(sender_name_raw, sender_email=contact_email)
    if entity_master.get("sender_name"):
        master_last, master_first = _split_person_name(
            str(entity_master.get("sender_name") or ""),
            sender_email=contact_email,
        )
        last_name = master_last or last_name
        first_name = master_first or entity_master.get("sender_firstname") or first_name
    best_invoice_preview: dict[str, Any] = {}
    amount_hint = None
    amount_net_hint = None
    amount_vat_hint = None
    amount_vat_percent_hint = None
    amount_gross_hint = None
    tax_exchange_hint = None
    invoice_date_hint = None
    invoice_no_hint = None
    prefill_candidates: dict[str, set[str]] = {
        "sender_company": set(),
        "sender_street": set(),
        "sender_hausnr": set(),
        "sender_plz": set(),
        "sender_city": set(),
        "recipient_company": set(),
        "recipient_street": set(),
        "recipient_hausnr": set(),
        "recipient_city": set(),
        "recipient_plz": set(),
        "invoice_nr": set(),
    }
    for att in attachments:
        preview = build_attachment_invoice_preview(item, att)
        prefill = preview.get("prefill") or {}
        for field in prefill_candidates:
            val = str(prefill.get(field) or "").strip()
            if val:
                prefill_candidates[field].add(val)
        if not best_invoice_preview or int(preview.get("fillable_count") or 0) > int(best_invoice_preview.get("fillable_count") or 0):
            best_invoice_preview = preview
        features = att.extracted_features or {}
        if not amount_hint and features.get("amount_hint"):
            amount_hint = features.get("amount_hint")
        if not amount_net_hint and features.get("amount_net_hint"):
            amount_net_hint = features.get("amount_net_hint")
        if not amount_vat_hint and features.get("amount_vat_hint"):
            amount_vat_hint = features.get("amount_vat_hint")
        if not amount_gross_hint and features.get("amount_gross_hint"):
            amount_gross_hint = features.get("amount_gross_hint")
        if not amount_vat_percent_hint and features.get("amount_vat_percent_hint"):
            amount_vat_percent_hint = features.get("amount_vat_percent_hint")
        if tax_exchange_hint is None and features.get("tax_exchange_hint") is not None:
            tax_exchange_hint = bool(features.get("tax_exchange_hint"))
        if not invoice_date_hint and features.get("invoice_date_hint"):
            invoice_date_hint = features.get("invoice_date_hint")
        feature_invoice = str(features.get("invoice_no") or "").strip()
        if (
            not invoice_no_hint
            and feature_invoice
            and ("nummer" not in feature_invoice.lower())
            and any(ch.isdigit() for ch in feature_invoice)
        ):
            invoice_no_hint = feature_invoice
        if not amount_hint and prefill.get("value_gross_euro"):
            amount_hint = prefill.get("value_gross_euro")
        if not amount_gross_hint and prefill.get("value_gross_euro"):
            amount_gross_hint = prefill.get("value_gross_euro")
        if not amount_net_hint and prefill.get("value_net_euro"):
            amount_net_hint = prefill.get("value_net_euro")
        if not amount_vat_hint and prefill.get("value_vat_euro"):
            amount_vat_hint = prefill.get("value_vat_euro")
        if tax_exchange_hint is None and prefill.get("tax_exchange") is not None:
            tax_exchange_hint = bool(prefill.get("tax_exchange"))
        if not invoice_date_hint and prefill.get("invoice_date"):
            invoice_date_hint = prefill.get("invoice_date")
        if not invoice_no_hint and prefill.get("invoice_nr"):
            invoice_no_hint = prefill.get("invoice_nr")
    best_prefill = best_invoice_preview.get("prefill") or {}
    canonical_total = amount_hint or amount_gross_hint or best_prefill.get("value_gross_euro")
    gross_candidate = amount_gross_hint or best_prefill.get("value_gross_euro")
    gross_out = gross_candidate
    gross_dec = _parse_euro_decimal(gross_candidate)
    total_dec = _parse_euro_decimal(canonical_total)
    if gross_dec is not None and total_dec is not None and gross_dec == total_dec:
        gross_out = None
    conflicting_fields = sorted([field for field, values in prefill_candidates.items() if len(values) > 1])
    def _pick_field(name: str, fallback: Any) -> Any:
        if name in conflicting_fields:
            return None
        return fallback
    suggestion = {
        "sender_name": last_name or db_prefill.get("sender_name") or None,
        "sender_firstname": first_name or db_prefill.get("sender_firstname") or None,
        "sender_company": _pick_field(
            "sender_company",
            entity_master.get("sender_company")
            or db_prefill.get("sender_company")
            or best_prefill.get("sender_company")
            or contact.get("sender_company"),
        ),
        "sender_street": _pick_field("sender_street", db_prefill.get("sender_street") or best_prefill.get("sender_street") or contact.get("sender_street")),
        "sender_hausnr": _pick_field("sender_hausnr", db_prefill.get("sender_hausnr") or best_prefill.get("sender_hausnr") or contact.get("sender_hausnr")),
        "sender_plz": _pick_field("sender_plz", db_prefill.get("sender_plz") or best_prefill.get("sender_plz") or contact.get("sender_plz")),
        "sender_city": _pick_field("sender_city", db_prefill.get("sender_city") or best_prefill.get("sender_city") or contact.get("sender_city")),
        "sender_country": db_prefill.get("sender_country") or best_prefill.get("sender_country") or "Deutschland",
        "sender_email": entity_master.get("sender_email") or db_prefill.get("sender_email") or contact.get("sender_email"),
        "recipient_name": None,
        "recipient_firstname": None,
        "recipient_company": None,
        "recipient_street": None,
        "recipient_hausnr": None,
        "recipient_city": None,
        "recipient_plz": None,
        "recipient_country": None,
        "invoice_nr": _pick_field("invoice_nr", invoice_no_hint),
        "invoice_date": invoice_date_hint or best_prefill.get("invoice_date"),
        "value_net_euro": amount_net_hint or best_prefill.get("value_net_euro"),
        "value_vat_euro": amount_vat_hint or best_prefill.get("value_vat_euro"),
        "value_vat_percent": amount_vat_percent_hint or best_prefill.get("value_vat_percent"),
        "value_gross_euro": gross_out if gross_out is not None else canonical_total,
        "tax_exchange": (
            tax_exchange_hint
            if tax_exchange_hint is not None
            else bool(best_prefill.get("tax_exchange"))
            if best_prefill.get("tax_exchange") is not None
            else not bool(amount_vat_hint or best_prefill.get("value_vat_euro"))
        ),
        "_db_prefill_used": bool(db_prefill),
        "_attachment_conflicts": conflicting_fields,
        "mandant_contact_id": None,
        "mandant_id": None,
        "currency": best_prefill.get("currency") or "EUR",
    }
    for key in (
        "invoice_nr",
        "invoice_date",
        "tax_id",
        "value_net_euro",
        "value_vat_euro",
        "value_vat_percent",
        "value_gross_euro",
        "tax_exchange",
        "currency",
    ):
        if _has_prefill_value(best_prefill.get(key)) and not _has_prefill_value(suggestion.get(key)):
            suggestion[key] = best_prefill.get(key)
    if batch_forward and len(attachments) == 1:
        preview = best_invoice_preview or build_attachment_invoice_preview(item, attachments[0])
        prefill = dict(preview.get("prefill") or {})
        for key in (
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
            "value_gross_euro",
            "value_net_euro",
            "value_vat_euro",
            "value_vat_percent",
            "tax_exchange",
            "currency",
        ):
            if _has_prefill_value(prefill.get(key)):
                suggestion[key] = prefill.get(key)
        contractor_match = dict(preview.get("contractor_match") or {})
        if contractor_match.get("contractor_id"):
            suggestion["contractor_id"] = contractor_match["contractor_id"]
        mandant_match = dict(preview.get("mandant_match") or {})
        if mandant_match.get("mandant_id"):
            suggestion["mandant_id"] = mandant_match["mandant_id"]
        if preview.get("mandant_contact_id"):
            suggestion["mandant_contact_id"] = preview.get("mandant_contact_id")
        return suggestion
    message_text = _build_message_text(item, attachments) or ""
    invoice_text = _invoice_text_from_attachments(attachments) or message_text
    party_fields = _extract_invoice_party_fields(invoice_text, db=db)
    from app.services.matchers.email_bool import resolve_matching_context
    from app.services.matchers.invoice_bool import (
        resolve_invoice_parties,
        resolve_mandant_recipient_contact_prefill,
    )

    sender_type_hint = "mandant" if str(item.entity_kind or "").strip() == "mandant" else "subunternehmer"
    invoice_type = _resolve_invoice_type(item=item, sender_type=sender_type_hint)
    matching_ctx = resolve_matching_context(item)
    attachment_name = attachments[0].attachment_name if attachments else None
    party_result = resolve_invoice_parties(
        db,
        item=item,
        invoice_text=invoice_text,
        invoice_type=invoice_type,
        ocr_party=party_fields,
        matching_context=matching_ctx,
        filename_hint=attachment_name,
    )
    invoice_type = str(party_result.get("invoice_type") or invoice_type)
    matched_mandant = party_result.get("mandant") or party_result.get("matched_mandant")
    if invoice_type == "outgoing":
        if party_result.get("sender_fields"):
            suggestion.update(party_result["sender_fields"])
        if party_result.get("recipient_fields"):
            suggestion.update(party_result["recipient_fields"])
        if party_result.get("mandant_id"):
            suggestion["mandant_id"] = party_result["mandant_id"]
        if party_result.get("customer_id"):
            suggestion["customer_id"] = party_result["customer_id"]
    elif matched_mandant is not None and party_result.get("recipient_fields"):
        suggestion.update(party_result["recipient_fields"])
        suggestion["mandant_id"] = str(matched_mandant.id)
        contact_prefill = resolve_mandant_recipient_contact_prefill(
            db,
            mandant_id=matched_mandant.id,
            recipient_company=matched_mandant.company_name,
            invoice_text=message_text,
        )
        suggestion["mandant_contact_id"] = contact_prefill.pop("mandant_contact_id", None)
        for key in ("recipient_name", "recipient_firstname"):
            if _has_prefill_value(contact_prefill.get(key)):
                suggestion[key] = contact_prefill.get(key)
    return suggestion


def _upsert_documents_email_projection(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
) -> None:
    folder_path = (item.source_folder_path or item.source_folder_name or "Inbox").strip() or "Inbox"
    folder_id = (
        (item.source_folder_id or item.graph_parent_folder_id or "").strip()
        or f"legacy:{hashlib.md5(f'{item.mailbox}:{folder_path}'.encode('utf-8')).hexdigest()}"
    )
    message_date = _parse_dt(item.received_at) or _parse_dt(item.sent_at) or item.committed_at or datetime.now(UTC)
    direction = _stage_item_direction(item)
    thread_key = _derive_thread_key(
        conversation_id=getattr(item, "conversation_id", None),
        internet_message_id=item.internet_message_id,
        message_id=item.message_id,
    )

    row = db.execute(
        select(DocumentsEmail).where(
            DocumentsEmail.mailbox == item.mailbox,
            DocumentsEmail.message_id_o365 == item.message_id,
            DocumentsEmail.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if row is None:
        row = DocumentsEmail(
            mailbox=item.mailbox,
            message_id_o365=item.message_id,
        )
        db.add(row)
        db.flush()

    row.internet_message_id = item.internet_message_id
    row.conversation_id = getattr(item, "conversation_id", None)
    row.thread_key = thread_key
    row.folder_id_o365 = folder_id
    row.folder_path = folder_path
    row.direction = direction
    row.sender_email = item.sender_email
    row.sender_name = item.sender_name
    row.subject = item.subject
    row.subject_normalized = (item.subject or "").strip().lower() or None
    row.body_text = _build_message_text(item, attachments)
    row.body_html = item.body_html
    row.message_date = message_date
    row.received_at = _parse_dt(item.received_at)
    row.sent_at = _parse_dt(item.sent_at)
    row.has_attachments = bool(item.has_attachments)
    row.classification_type = item.classification_type
    row.entity_kind = item.entity_kind
    row.matching_score = item.matching_score
    row.processing_state = "committed"
    row.mandant_id = (
        UUID(item.prematch_entity_id)
        if item.entity_kind == "mandant" and item.prematch_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", item.prematch_entity_id)
        else None
    )
    row.mandant_contact_id = None
    row.classification_snapshot_json = {
        "matching_reasons": item.matching_reasons,
        "matching_quality": item.matching_quality,
        "prematch": {
            "entity_kind": item.entity_kind,
            "entity_id": item.prematch_entity_id,
            "label": item.prematch_label,
            "confidence": item.prematch_confidence,
            "reason": item.prematch_reason,
        },
    }
    row.source_storage_id = None
    db.flush()

    existing_hashes = set(
        db.execute(
            select(DocumentsEmailAttachment.file_hash).where(
                DocumentsEmailAttachment.email_id == row.id,
                DocumentsEmailAttachment.deleted_at.is_(None),
            )
        ).scalars().all()
    )
    for att in attachments:
        if att.file_hash in existing_hashes:
            continue
        document_id = None
        existing_doc = (att.existing_document_id or "").strip()
        if re.fullmatch(r"[0-9a-fA-F-]{36}", existing_doc):
            document_id = UUID(existing_doc)
        storage_path = str(att.storage_path or "").strip() or None
        db.add(
            DocumentsEmailAttachment(
                email_id=row.id,
                attachment_name=att.attachment_name,
                mime_type=att.mime_type,
                size_bytes=att.size_bytes,
                file_hash=att.file_hash,
                document_id=document_id,
                storage_path=storage_path,
            )
        )

    existing_matches = db.execute(
        select(DocumentsEmailMatch).where(
            DocumentsEmailMatch.email_id == row.id,
            DocumentsEmailMatch.deleted_at.is_(None),
        )
    ).scalars().all()
    for existing in existing_matches:
        existing.deleted_at = datetime.now(UTC)
    if item.entity_kind and item.entity_kind != "unknown":
        db.add(
            DocumentsEmailMatch(
                email_id=row.id,
                entity_type=item.entity_kind,
                entity_id=item.prematch_entity_id,
                confidence=item.prematch_confidence or item.matching_score,
                reason=item.prematch_reason,
                is_primary=True,
            )
        )

    folder_row = db.execute(
        select(DocumentsEmailFolder).where(
            DocumentsEmailFolder.mailbox == row.mailbox,
            DocumentsEmailFolder.folder_id_o365 == folder_id,
            DocumentsEmailFolder.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if folder_row is None:
        folder_row = DocumentsEmailFolder(
            mailbox=row.mailbox,
            folder_id_o365=folder_id,
            parent_folder_id_o365=None,
            display_name=folder_path.split("/")[-1] or "Inbox",
            relative_path=folder_path,
            depth=max(0, len([p for p in folder_path.split("/") if p]) - 1),
            is_selectable=True,
        )
        db.add(folder_row)

    folder_counts = db.execute(
        select(
            func.count(DocumentsEmail.id),
            func.max(DocumentsEmail.message_date),
        ).where(
            DocumentsEmail.deleted_at.is_(None),
            DocumentsEmail.mailbox == row.mailbox,
            DocumentsEmail.folder_id_o365 == folder_id,
            DocumentsEmail.processing_state.in_(["matched_confirmed", "committed"]),
        )
    ).one()
    folder_row.message_count = int(folder_counts[0] or 0)
    folder_row.latest_message_date = folder_counts[1]

    thread_row = db.execute(
        select(DocumentsEmailThread).where(
            DocumentsEmailThread.mailbox == row.mailbox,
            DocumentsEmailThread.thread_key == thread_key,
            DocumentsEmailThread.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if thread_row is None:
        thread_row = DocumentsEmailThread(
            mailbox=row.mailbox,
            thread_key=thread_key,
        )
        db.add(thread_row)

    thread_counts = db.execute(
        select(
            func.count(DocumentsEmail.id),
            func.max(DocumentsEmail.message_date),
            func.min(DocumentsEmail.subject_normalized),
        ).where(
            DocumentsEmail.deleted_at.is_(None),
            DocumentsEmail.mailbox == row.mailbox,
            DocumentsEmail.thread_key == thread_key,
            DocumentsEmail.processing_state.in_(["matched_confirmed", "committed"]),
        )
    ).one()
    thread_row.message_count = int(thread_counts[0] or 0)
    thread_row.last_message_date = thread_counts[1]
    thread_row.subject_normalized = thread_counts[2]
    thread_row.participants_json = {"senders": [row.sender_email] if row.sender_email else []}

    from app.models.document_invoice import DocumentInvoice
    from sqlalchemy import select as sa_select

    linked_invoices = db.execute(
        sa_select(DocumentInvoice).where(
            DocumentInvoice.deleted_at.is_(None),
            DocumentInvoice.mailbox == row.mailbox,
            DocumentInvoice.source_email_id == row.id,
        )
    ).scalars().all()
    if not linked_invoices:
        linked_invoices = db.execute(
            sa_select(DocumentInvoice).where(
                DocumentInvoice.deleted_at.is_(None),
                DocumentInvoice.mailbox == row.mailbox,
                DocumentInvoice.message_id_o365 == row.message_id_o365,
            )
        ).scalars().all()
    from app.services import invoice_commit_resolution

    for inv in linked_invoices:
        invoice_commit_resolution.recompute_invoice_correctness(db, invoice_id=inv.id)


def _persist_stage_item_to_storage(db: Session, *, item: MailStageItem) -> MailStorage:
    """DEPRECATED: mail_storage write path — replaced by documents_emails projection on commit."""
    attachments = db.execute(
        select(MailStageAttachment).where(
            MailStageAttachment.mail_stage_item_id == item.id,
            MailStageAttachment.deleted_at.is_(None),
        )
    ).scalars().all()

    committed_paths: dict[str, str] = {}
    for att in attachments:
        source_path = Path(att.storage_path)
        target_path = _committed_mail_attachment_path(item, att)
        try:
            if source_path.exists():
                shutil.copy2(source_path, target_path)
                committed_paths[str(att.id)] = str(target_path)
            else:
                committed_paths[str(att.id)] = att.storage_path
        except Exception:
            committed_paths[str(att.id)] = att.storage_path

    attachment_json = [
        {
            "name": a.attachment_name,
            "mime_type": a.mime_type,
            "size_bytes": a.size_bytes,
            "file_hash": a.file_hash,
            "existing_document_id": a.existing_document_id,
            "is_duplicate": a.is_duplicate,
            "raw_storage_path": a.storage_path,
            "committed_storage_path": committed_paths.get(str(a.id), a.storage_path),
        }
        for a in attachments
    ]

    storage = db.execute(
        select(MailStorage)
        .where(
            MailStorage.message_mailbox == item.mailbox,
            MailStorage.message_id_o365 == item.message_id,
            MailStorage.deleted_at.is_(None),
        )
        .order_by(MailStorage.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()

    if storage is None:
        storage = MailStorage(
            id_intern=str(item.id),
            message_id_o365=item.message_id,
            internet_message_id=item.internet_message_id,
            message_folder=item.source_folder_name,
            message_sender_email=item.sender_email,
            message_sender_name=item.sender_name,
            message_empfaenger_email=None,
            message_subject=item.subject,
            message_text=_build_message_text(item, attachments),
            message_mailbox=item.mailbox,
            message_attachments_json={"attachments": attachment_json},
            message_send_date=item.sent_at,
            message_received_date=item.received_at,
            message_classified_date=datetime.now(UTC),
            classification_type=item.classification_type,
            entity_kind=item.entity_kind,
            matching_score=item.matching_score,
            matching_quality=item.matching_quality,
            matching_reasons_json=item.matching_reasons,
            processing_state="committed",
            committed_at=item.committed_at,
            source_stage_item_id=item.id,
        )
        db.add(storage)
        db.flush()
    else:
        storage.message_folder = item.source_folder_name
        storage.message_sender_email = item.sender_email
        storage.message_sender_name = item.sender_name
        storage.message_subject = item.subject
        storage.message_text = _build_message_text(item, attachments)
        storage.message_attachments_json = {"attachments": attachment_json}
        storage.message_send_date = item.sent_at
        storage.message_received_date = item.received_at
        storage.message_classified_date = datetime.now(UTC)
        storage.classification_type = item.classification_type
        storage.entity_kind = item.entity_kind
        storage.matching_score = item.matching_score
        storage.matching_quality = item.matching_quality
        storage.matching_reasons_json = item.matching_reasons
        storage.processing_state = "committed"
        storage.committed_at = item.committed_at
        storage.source_stage_item_id = item.id
        db.flush()

    existing_hashes = set(
        db.execute(
            select(MailStorageAttachment.file_hash).where(
                MailStorageAttachment.mail_storage_id == storage.id,
                MailStorageAttachment.deleted_at.is_(None),
            )
        ).scalars().all()
    )

    for att in attachments:
        if att.file_hash in existing_hashes:
            continue
        db.add(
            MailStorageAttachment(
                mail_storage_id=storage.id,
                attachment_name=att.attachment_name,
                mime_type=att.mime_type,
                size_bytes=att.size_bytes,
                file_hash=att.file_hash,
                storage_path=committed_paths.get(str(att.id), att.storage_path),
                ocr_text=att.ocr_text,
                ocr_status=att.ocr_status,
                text_is_empty=att.text_is_empty,
                extracted_features_json=att.extracted_features,
                existing_document_id=att.existing_document_id,
                is_duplicate=att.is_duplicate,
            )
        )
    db.flush()
    _upsert_documents_email_projection(db, item=item, attachments=attachments)
    _sync_invoice_documents_from_stage_item(db, item=item, attachments=attachments)
    _sync_invoice_attachment_documents_from_stage_item(db, item=item, attachments=attachments)
    _sync_invoice_attachment_documents_from_stage_item(db, item=item, attachments=attachments)
    _sync_timesheet_documents_from_stage_item(db, item=item, attachments=attachments)
    _sync_contract_documents_from_stage_item(db, item=item, attachments=attachments)
    _sync_order_documents_from_stage_item(db, item=item, attachments=attachments)
    _sync_bank_statement_documents_from_stage_item(db, item=item, attachments=attachments)
    _sync_customer_documents_from_stage_item(db, item=item, attachments=attachments)
    _sync_non_invoice_documents_from_stage_item(db, item=item, attachments=attachments)
    process_pending_sharepoint_invoice_copies(db, limit=10)
    process_pending_sharepoint_order_copies(db, limit=10)
    process_pending_sharepoint_contract_copies(db, limit=10)
    process_pending_sharepoint_bank_statement_copies(db, limit=10)
    return storage


def _resolve_document_type_id(db: Session, code: str) -> UUID | None:
    row = db.execute(
        select(DocumentType.id)
        .where(DocumentType.code == code)
        .order_by(DocumentType.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    return row


def _document_type_label_de(db: Session, *, code: str | None) -> str | None:
    effective = _effective_doc_type_code(code or "")
    if not effective:
        return None
    label = db.execute(
        text(
            "SELECT label_de FROM document_types "
            "WHERE code::text = :code AND deleted_at IS NULL LIMIT 1"
        ),
        {"code": effective},
    ).scalar_one_or_none()
    return str(label) if label else effective


def _resolve_document_type_storage_table(db: Session, code: str) -> str:
    from app.services.doc_type_registry import normalize_storage_table

    row = db.execute(
        select(DocumentType.storage_data_table, DocumentType.storage_target_table)
        .where(DocumentType.code == code)
        .order_by(DocumentType.created_at.desc())
        .limit(1)
    ).one_or_none()
    if row is None:
        return normalize_storage_table(None)
    storage_data_table, storage_target_table = row
    value = str(storage_data_table or storage_target_table or "").strip().lower()
    return normalize_storage_table(value)


def _resolve_commit_storage_table(db: Session, code: str, entity_kind: str | None) -> str:
    from app.services.doc_type_registry import normalize_storage_table

    base = _resolve_document_type_storage_table(db, code)
    kind = str(entity_kind or "").strip()
    if normalize_storage_table(base) == normalize_storage_table("documents") and kind in CUSTOMER_ENTITY_KINDS:
        return "documents_projects"
    return base


def _assert_classification_allowed_for_entity(
    db: Session,
    *,
    code: str | None,
    entity_kind: str | None,
) -> None:
    """No-op: commit must not be blocked by document_types.allowed_entity_kinds."""
    del db, code, entity_kind


def _resolve_customer_document_parties(
    db: Session,
    *,
    item: MailStageItem,
) -> tuple[UUID | None, UUID | None, UUID | None]:
    kind = str(item.entity_kind or "").strip()
    prematch = str(item.prematch_entity_id or "").strip()
    if not prematch or not re.fullmatch(r"[0-9a-fA-F-]{36}", prematch):
        return None, None, None
    entity_uuid = UUID(prematch)
    if kind == "kunde":
        return entity_uuid, None, None
    if kind == "kundenkontakt":
        contact = db.get(CustomerContact, entity_uuid)
        if not contact or contact.deleted_at is not None:
            return None, None, None
        return contact.customer_id, contact.id, None
    if kind == "mandant":
        return None, None, entity_uuid
    return None, None, None


def _classification_storage_table(db: Session, classification_code: str | None) -> str:
    code = _effective_doc_type_code(classification_code or "")
    if not code:
        from app.services.doc_type_registry import STORAGE_SUSCHEINE

        return STORAGE_SUSCHEINE
    return _resolve_document_type_storage_table(db, code)


def _valid_document_type_codes(db: Session) -> set[str]:
    rows = db.execute(
        text(
            "SELECT code::text AS code FROM document_types WHERE deleted_at IS NULL"
        )
    ).all()
    return {str(code) for (code,) in rows if str(code or "").strip()}


def _default_commit_mandant_id(db: Session) -> UUID | None:
    return db.execute(
        select(Mandant.id).where(
            Mandant.deleted_at.is_(None),
            Mandant.company_name_normalized == "askb_anlagenservice",
        ).limit(1)
    ).scalar_one_or_none()


def _invoice_text_from_attachments(attachments: list[MailStageAttachment]) -> str:
    parts: list[str] = []
    for att in attachments:
        features = att.extracted_features if isinstance(att.extracted_features, dict) else {}
        for key in ("invoices_text_original", "invoice_text_german", "translation_text_de"):
            value = str(features.get(key) or "").strip()
            if value:
                parts.append(value)
        ocr = str(att.ocr_text or "").strip()
        if ocr:
            parts.append(ocr)
    return "\n".join(parts)


def _stage_item_direction(item: MailStageItem) -> str:
    reasons = dict(item.matching_reasons or {})
    persisted = str(reasons.get("mail_direction") or "").strip().lower()
    if persisted in {"sent", "received"}:
        return persisted
    return _infer_mail_direction(
        source_folder_path=item.source_folder_path,
        source_folder_name=item.source_folder_name,
        sender_email=item.sender_email,
        mailbox=item.mailbox,
    )


_IASP_MANDANT_UUID_STR = "15892c45-3e64-4cc5-8f02-fb459892eccb"


def _resolve_commit_mandant_id(
    db: Session,
    *,
    item: MailStageItem,
    suggestion: dict[str, Any],
    attachments: list[MailStageAttachment],
) -> UUID | None:
    raw = str(suggestion.get("mandant_id") or "").strip()
    if raw and re.fullmatch(r"[0-9a-fA-F-]{36}", raw):
        if raw.lower() == _IASP_MANDANT_UUID_STR:
            logger.warning("_resolve_commit_mandant_id: blocked IASP mandant from suggestion for item=%s", item.id)
            return None
        return UUID(raw)
    message_text = _build_message_text(item, attachments) or ""
    invoice_text = _invoice_text_from_attachments(attachments) or message_text
    sender_type = (
        "lieferant"
        if item.entity_kind == "lieferant"
        else ("mandant" if item.entity_kind == "mandant" else ("kunde" if item.entity_kind == "kunde" else "subunternehmer"))
    )
    invoice_type = _resolve_invoice_type(item=item, sender_type=sender_type)
    if invoice_type == "outgoing":
        from app.services.matchers.invoice_bool import resolve_mandant_sender_by_email

        mandant, _, _meta = resolve_mandant_sender_by_email(
            db,
            mailbox=item.mailbox,
            sender_email=item.sender_email,
            invoice_text=invoice_text,
        )
        if mandant is not None:
            return mandant.id
    from app.services.matchers.invoice_bool import resolve_validated_mandant_recipient

    matched_mandant, _, _meta = resolve_validated_mandant_recipient(
        db,
        invoice_text=invoice_text,
    )
    if matched_mandant is not None:
        return matched_mandant.id
    if item.entity_kind == "mandant":
        prematch_id = str(item.prematch_entity_id or "").strip()
        if prematch_id and re.fullmatch(r"[0-9a-fA-F-]{36}", prematch_id):
            if prematch_id.lower() == _IASP_MANDANT_UUID_STR:
                logger.warning("_resolve_commit_mandant_id: blocked IASP mandant from prematch for item=%s", item.id)
                return None
            mandant = db.get(Mandant, UUID(prematch_id))
            if mandant is not None and mandant.deleted_at is None:
                return mandant.id
    return None


def _lookup_documents_email_id(db: Session, *, mailbox: str, message_id: str) -> UUID | None:
    return db.execute(
        select(DocumentsEmail.id).where(
            DocumentsEmail.mailbox == mailbox,
            DocumentsEmail.message_id_o365 == message_id,
            DocumentsEmail.deleted_at.is_(None),
        )
    ).scalar_one_or_none()


def _sync_invoice_documents_from_stage_item(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
) -> dict[str, Any]:
    duplicate_skips: list[dict[str, Any]] = []
    blocked_syncs: list[dict[str, Any]] = []
    committed_count = 0
    invoice_attachments = [
        att
        for att in attachments
        if _effective_doc_type_code(_attachment_classification_code(att, item)) in INVOICE_CLASSIFICATIONS
    ]
    if not invoice_attachments:
        return {
            "duplicate_skips": duplicate_skips,
            "blocked_syncs": blocked_syncs,
            "committed_count": committed_count,
        }
    source_email_id = _lookup_documents_email_id(db, mailbox=item.mailbox, message_id=item.message_id)
    batch_forward = _is_batch_invoice_forward_item(item)
    default_sender_type, default_sender_reference_id = _resolve_commit_sender_context(item)
    if not batch_forward and default_sender_type == "subunternehmer" and default_sender_reference_id:
        from app.services.matchers.invoice_bool import resolve_subcontractor_contractor_id

        contractor_id = resolve_subcontractor_contractor_id(
            db, entity_kind=item.entity_kind, entity_id=default_sender_reference_id
        )
        if contractor_id is not None:
            default_sender_reference_id = str(contractor_id)
    for att in invoice_attachments:
        att_raw_code = _attachment_classification_code(att, item)
        effective_code = _effective_doc_type_code(att_raw_code)
        if effective_code not in INVOICE_CLASSIFICATIONS:
            continue
        doc_type_code = CLASSIFICATION_TO_DOC_TYPE.get(att_raw_code) or effective_code
        if not doc_type_code:
            continue
        doc_type_id = _resolve_document_type_id(db, doc_type_code)
        if not doc_type_id:
            continue
        storage_table = _resolve_document_type_storage_table(db, doc_type_code)
        if storage_table != "documents_invoices":
            continue
        suggestion = _build_takeover_suggestion(db, item, [att])
        preview = build_attachment_invoice_preview(item, att)
        prefill = dict(preview.get("prefill") or {})
        for key in set(INVOICE_AUTO_EXTRACTION_FIELDS) | {"tax_id", "currency"}:
            if _has_prefill_value(prefill.get(key)) and not _has_prefill_value(suggestion.get(key)):
                suggestion[key] = prefill.get(key)
        for key, value in prefill.items():
            if _has_prefill_value(value):
                suggestion[key] = value
        sender_type, sender_reference_id = _resolve_attachment_commit_sender_context(
            db,
            item=item,
            attachment=att,
            suggestion=suggestion,
        )
        if not sender_reference_id:
            sender_type = default_sender_type
            sender_reference_id = default_sender_reference_id
        mandant_id = _resolve_commit_mandant_id(db, item=item, suggestion=suggestion, attachments=[att])
        from app.models.mandant import Mandant
        from app.services.matchers.invoice_bool import mandant_recipient_db_fields, resolve_invoice_parties
        from app.services.matchers.email_bool import resolve_matching_context

        invoice_text = (
            (att.extracted_features or {}).get("translation_text_de")
            or att.ocr_text
            or _build_message_text(item, [att])
            or ""
        )
        party_fields = _extract_invoice_party_fields(invoice_text, db=db)
        invoice_type = _resolve_invoice_type(
            item=item,
            sender_type=sender_type,
            attachment=att,
            party_fields=party_fields,
            doc_type_code=doc_type_code,
        )
        party_result = resolve_invoice_parties(
            db,
            item=item,
            invoice_text=invoice_text,
            invoice_type=invoice_type or "incoming",
            ocr_party=party_fields,
            matching_context=resolve_matching_context(item),
            filename_hint=att.attachment_name,
        )
        if party_result.get("sender_fields"):
            for key, value in dict(party_result["sender_fields"] or {}).items():
                if _has_prefill_value(value):
                    suggestion[key] = value
        if party_result.get("recipient_fields"):
            for key, value in dict(party_result["recipient_fields"] or {}).items():
                if _has_prefill_value(value) and not _has_prefill_value(suggestion.get(key)):
                    suggestion[key] = value
        if party_result.get("mandant_id") and not _has_prefill_value(suggestion.get("mandant_id")):
            suggestion["mandant_id"] = party_result["mandant_id"]
        if batch_forward:
            for key in (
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
            ):
                if _has_prefill_value(prefill.get(key)):
                    suggestion[key] = prefill.get(key)
            if preview.get("mandant_match", {}).get("mandant_id"):
                suggestion["mandant_id"] = preview["mandant_match"]["mandant_id"]
            if preview.get("mandant_contact_id"):
                suggestion["mandant_contact_id"] = preview.get("mandant_contact_id")
        elif mandant_id is not None:
            mandant_row = db.get(Mandant, mandant_id)
            if mandant_row is not None and mandant_row.deleted_at is None:
                suggestion.update(mandant_recipient_db_fields(mandant_row))
                suggestion["mandant_id"] = str(mandant_id)
        else:
            mandant_match = dict(preview.get("mandant_match") or {})
            if mandant_match.get("mandant_id"):
                suggestion["mandant_id"] = mandant_match["mandant_id"]
            for key in (
                "recipient_name",
                "recipient_firstname",
                "recipient_company",
                "recipient_street",
                "recipient_hausnr",
                "recipient_city",
                "recipient_plz",
                "recipient_country",
                "mandant_contact_id",
            ):
                if _has_prefill_value(prefill.get(key)):
                    suggestion[key] = prefill.get(key)
                elif key != "mandant_contact_id":
                    suggestion[key] = None
            if not mandant_match.get("mandant_id") and not _has_prefill_value(prefill.get("recipient_company")):
                suggestion["mandant_id"] = None
        prepared = _prepare_commit_file(att)
        if prepared.get("convert_error"):
            logger.warning(
                "skip_invoice_sync attachment=%s reason=%s",
                att.id,
                prepared.get("convert_error"),
            )
            continue
        source_path = Path(prepared["primary_path"])
        if not source_path.exists():
            continue
        default_payload = {
            "storage_data_table": storage_table,
            "original_filename": att.attachment_name,
            "mime_type": prepared["primary_mime"],
            "size_bytes": att.size_bytes,
            "content_hash": att.file_hash,
            "source_file_path": prepared.get("source_file_path"),
            "source_original_filename": prepared.get("source_original_filename"),
            "source_mime_type": prepared.get("source_mime_type"),
            "sender_type": sender_type,
            "sender_reference_id": sender_reference_id,
            "mandant_id": str(mandant_id) if mandant_id else (
                suggestion.get("mandant_id") or (
                    item.prematch_entity_id
                    if item.entity_kind == "mandant" and sender_reference_id
                    else None
                )
            ),
            "mailbox": item.mailbox,
            "message_id_o365": item.message_id,
            "invoice_type": invoice_type,
            "paid_status": "open",
            "classification_status": "not_finalized",
            "invoice_nr": suggestion.get("invoice_nr"),
            "invoice_date": suggestion.get("invoice_date"),
            "tax_id": suggestion.get("tax_id") or prefill.get("tax_id"),
            "value_gross_euro": suggestion.get("value_gross_euro"),
            "value_net_euro": suggestion.get("value_net_euro"),
            "value_vat_euro": suggestion.get("value_vat_euro"),
            "value_vat_percent": suggestion.get("value_vat_percent"),
            "tax_exchange": suggestion.get("tax_exchange"),
            "currency": suggestion.get("currency") or "EUR",
            "sender_name": suggestion.get("sender_name"),
            "sender_firstname": suggestion.get("sender_firstname"),
            "sender_company": suggestion.get("sender_company"),
            "sender_street": suggestion.get("sender_street"),
            "sender_hausnr": suggestion.get("sender_hausnr"),
            "sender_plz": suggestion.get("sender_plz"),
            "sender_city": suggestion.get("sender_city"),
            "sender_country": suggestion.get("sender_country"),
            "sender_email": suggestion.get("sender_email"),
            "recipient_name": suggestion.get("recipient_name"),
            "recipient_firstname": suggestion.get("recipient_firstname"),
            "recipient_company": suggestion.get("recipient_company"),
            "recipient_street": suggestion.get("recipient_street"),
            "recipient_hausnr": suggestion.get("recipient_hausnr"),
            "recipient_city": suggestion.get("recipient_city"),
            "recipient_plz": suggestion.get("recipient_plz"),
            "recipient_country": suggestion.get("recipient_country"),
            "invoices_text_original": (att.extracted_features or {}).get("invoices_text_original") or att.ocr_text,
            "invoice_text_german": (att.extracted_features or {}).get("invoice_text_german")
            or (att.extracted_features or {}).get("translation_text_de"),
            "policy_decision_version": "invoice-policy-v1",
        }
        mandant_contact_id = suggestion.get("mandant_contact_id")
        if mandant_contact_id:
            try:
                default_payload["mandant_contact_id"] = UUID(str(mandant_contact_id))
            except (ValueError, TypeError):
                default_payload["mandant_contact_id"] = None
        else:
            default_payload["mandant_contact_id"] = None
        commit_preview = dict(preview)
        commit_preview["prefill"] = {
            **dict(preview.get("prefill") or {}),
            **{key: value for key, value in suggestion.items() if _has_prefill_value(value)},
        }
        commit_result = commit_for_doctype(
            db,
            doc_type_code=doc_type_code,
            decision=None,
            target=CommitTarget(
                scope="stage",
                file_path=str(source_path),
                original_filename=att.attachment_name,
                mime_type=prepared["primary_mime"],
                size_bytes=att.size_bytes,
                content_hash=att.file_hash,
                ocr_text=att.ocr_text,
                stage_item=item,
                stage_attachment=att,
                extra={
                    "suggestion": suggestion,
                    "preview": commit_preview,
                    "prepared": prepared,
                    "default_payload": default_payload,
                    "source_email_id": source_email_id,
                    "sender_type": sender_type,
                    "sender_reference_id": sender_reference_id,
                    "incoming_invoice_path_builder": _incoming_invoice_document_path,
                    "wrong_invoice_path_builder": _wrong_invoice_document_path,
                    "mark_sharepoint_pending": _mark_invoice_sharepoint_pending,
                    "mark_wrong_sharepoint_pending": _mark_invoice_wrong_sharepoint_pending,
                    "force_commit": True,
                },
            ),
        )
        if commit_result.status == "blocked":
            blocked_syncs.append(
                {
                    "attachment_id": str(att.id),
                    "message": str(commit_result.message or "commit_not_eligible"),
                    "edge_case_report": dict((commit_result.details or {}).get("edge_case_report") or {}),
                }
            )
            logger.warning(
                "skip_invoice_sync attachment=%s blocked=%s",
                att.id,
                commit_result.message,
            )
            continue
        if commit_result.skipped and commit_result.status != "committed":
            if str(commit_result.message or "").startswith("duplicate"):
                duplicate_skips.append(
                    {
                        "attachment_id": str(att.id),
                        "message": str(commit_result.message or "duplicate_skipped"),
                        "existing_invoice_id": str(commit_result.document_id or "") or None,
                    }
                )
            continue
        if commit_result.status == "committed":
            committed_count += 1
            details = dict(commit_result.details or {})
            if details.get("duplicate_enriched") or details.get("content_hash_match"):
                duplicate_skips.append(
                    {
                        "attachment_id": str(att.id),
                        "message": "duplicate_enriched",
                        "existing_invoice_id": str(commit_result.document_id or "") or None,
                    }
                )
    return {
        "duplicate_skips": duplicate_skips,
        "blocked_syncs": blocked_syncs,
        "committed_count": committed_count,
    }


def _invoice_attachment_document_path(item: MailStageItem, attachment: MailStageAttachment) -> Path:
    root = Path(settings.documents_storage_root).parent / "rechnungsanhang"
    root.mkdir(parents=True, exist_ok=True)
    stem = _safe_storage_name(attachment.attachment_name, "anhang.pdf")
    target = root / f"{attachment.file_hash[:12]}_{stem}"
    if not target.exists():
        return target
    idx = 1
    while True:
        candidate = root / f"{target.stem}_{idx:02d}{target.suffix}"
        if not candidate.exists():
            return candidate
        idx += 1


def _sync_invoice_attachment_documents_from_stage_item(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
) -> None:
    from app.services import document_invoices_attachments

    attachment_rows = [
        att
        for att in attachments
        if _effective_doc_type_code(_attachment_classification_code(att, item)) == "invoice_attachment"
    ]
    if not attachment_rows:
        return
    source_email_id = _lookup_documents_email_id(db, mailbox=item.mailbox, message_id=item.message_id)
    doc_type_code = "invoice_attachment"
    if _resolve_document_type_storage_table(db, doc_type_code) != "documents_invoices_attachments":
        return
    for att in attachment_rows:
        prepared = _prepare_commit_file(att)
        if prepared.get("convert_error"):
            logger.warning(
                "skip_invoice_attachment_sync attachment=%s reason=%s",
                att.id,
                prepared.get("convert_error"),
            )
            continue
        source_path = Path(prepared["primary_path"])
        if not source_path.exists():
            continue
        accepted = _attachment_matcher_accepted_fields(item=item, att=att, doc_type_code=doc_type_code, db=db)
        text_de = (att.extracted_features or {}).get("translation_text_de") or att.ocr_text or ""
        payload = {
            "storage_data_table": "documents_invoices_attachments",
            "original_filename": att.attachment_name,
            "mime_type": prepared["primary_mime"],
            "size_bytes": att.size_bytes,
            "content_hash": att.file_hash,
            "source_file_path": prepared.get("source_file_path"),
            "source_original_filename": prepared.get("source_original_filename"),
            "source_mime_type": prepared.get("source_mime_type"),
            "invoice_nr": accepted.get("invoice_nr"),
            "bestellnummer": accepted.get("bestellnummer"),
            "projektnummer": accepted.get("projektnummer"),
            "kostenart": accepted.get("kostenart"),
            "value_net_euro": accepted.get("value_net_euro"),
            "currency": accepted.get("currency") or "EUR",
            "line_items": accepted.get("line_items"),
            "ocr_text": (att.extracted_features or {}).get("invoices_text_original") or att.ocr_text,
            "invoice_text_german": text_de,
            "classification_status": "not_finalized",
            "mailbox": item.mailbox,
            "message_id_o365": item.message_id,
        }
        target_path = _invoice_attachment_document_path(item, att)
        shutil.copy2(source_path, target_path)
        payload["file_path"] = str(target_path)
        payload["new_filename"] = target_path.name
        document_invoices_attachments.upsert_by_storage_payload(
            db,
            payload=payload,
            source_stage_item_id=item.id,
            source_stage_attachment_id=att.id,
            source_email_id=source_email_id,
        )


def _sync_typed_storage_documents_from_stage_item(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
    expected_codes: set[str],
    storage_table: str,
    upsert_fn: Any,
    category: str,
    bucket: str,
    field_builder: Any,
    preferred_name_builder: Any = None,
    after_upsert: Any = None,
) -> None:
    effective_code = _effective_doc_type_code(item.classification_type)
    if effective_code not in expected_codes:
        return
    doc_type_code = CLASSIFICATION_TO_DOC_TYPE.get(item.classification_type) or effective_code
    if not doc_type_code:
        return
    if _resolve_document_type_storage_table(db, doc_type_code) != storage_table:
        return
    suggestion = _build_takeover_suggestion(db, item, attachments)
    mandant_id = _resolve_commit_mandant_id(db, item=item, suggestion=suggestion, attachments=attachments)
    source_email_id = _lookup_documents_email_id(db, mailbox=item.mailbox, message_id=item.message_id)
    sender_type, sender_reference_id = _resolve_commit_sender_context(item)
    for att in attachments:
        prepared = _prepare_commit_file(att)
        if prepared.get("convert_error"):
            logger.warning(
                "skip_typed_sync attachment=%s table=%s reason=%s",
                att.id,
                storage_table,
                prepared.get("convert_error"),
            )
            continue
        source_path = Path(prepared["primary_path"])
        if not source_path.exists():
            continue
        accepted = _attachment_matcher_accepted_fields(item=item, att=att, doc_type_code=doc_type_code, db=db)
        # Apply user-saved manual edits (from upsert_document_metadata) as overrides.
        # Only non-empty registry keys are merged; empty/None values are no-op (same
        # semantics as _patch_document_meta). This ensures user edits committed via
        # DOKUMENTDATA SPEICHERN win over auto-prefill from the matcher.
        _att_manual = dict((att.extracted_features or {}).get("document_meta_manual") or {})
        if _att_manual:
            for _key in _allowed_manual_fields(doc_type_code):
                _val = _att_manual.get(_key)
                if _key in _LIST_MANUAL_KEYS:
                    if isinstance(_val, list) and _val:
                        accepted[_key] = _val
                elif _val is not None and str(_val).strip():
                    accepted[_key] = _val
        payload = {
            "storage_data_table": storage_table,
            "original_filename": att.attachment_name,
            "mime_type": prepared["primary_mime"],
            "size_bytes": att.size_bytes,
            "content_hash": att.file_hash,
            "source_file_path": prepared.get("source_file_path"),
            "source_original_filename": prepared.get("source_original_filename"),
            "source_mime_type": prepared.get("source_mime_type"),
            "sender_type": sender_type,
            "sender_reference_id": sender_reference_id,
            "mandant_id": str(mandant_id) if mandant_id else None,
            "mailbox": item.mailbox,
            "message_id_o365": item.message_id,
            "document_text_original": (att.extracted_features or {}).get("invoices_text_original") or att.ocr_text,
            "document_text_german": (att.extracted_features or {}).get("invoice_text_german")
            or (att.extracted_features or {}).get("translation_text_de"),
        }
        payload.update(field_builder(accepted, suggestion))
        preferred_name = None
        if preferred_name_builder is not None:
            preferred_name = preferred_name_builder(
                db,
                item=item,
                attachment=att,
                accepted=accepted,
                suggestion=suggestion,
                bucket=bucket,
            )
        target_path = _typed_storage_commit_path(
            item=item,
            attachment=att,
            category=category,
            bucket=bucket,
            preferred_name=preferred_name,
            db=db,
        )
        shutil.copy2(source_path, target_path)
        payload["file_path"] = str(target_path)
        payload["new_filename"] = target_path.name
        row = upsert_fn(
            db,
            payload=payload,
            source_stage_item_id=item.id,
            source_email_id=source_email_id,
        )
        if after_upsert is not None:
            after_upsert(db, row=row, item=item, bucket=bucket, accepted=accepted)


def _parse_hhmm_time(value: Any) -> "time | None":
    """Parse 'HH:MM' or 'HH:MM:SS' string into a Python time object."""
    from datetime import time as time_cls

    if value is None or str(value).strip() == "":
        return None
    if isinstance(value, time_cls):
        return value
    raw = str(value).strip()
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            from datetime import datetime as dt_cls

            return dt_cls.strptime(raw[:8], fmt).time()
        except ValueError:
            continue
    return None


def _persist_timesheet_lines(
    db: Session,
    *,
    timesheet_row: DocumentTimesheet,
    lines: list[dict[str, Any]],
    item: MailStageItem,
    worker_entity_id: str | None = None,
) -> None:
    if not lines:
        return
    db.execute(
        delete(DocumentTimesheetLine).where(DocumentTimesheetLine.timesheet_id == timesheet_row.id)
    )
    # Document-driven worker entity takes precedence over the mail prematch
    # (the timesheet worker is not the mail sender/recipient).
    sub_id = None
    if worker_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", str(worker_entity_id)):
        sub_id = UUID(str(worker_entity_id))
    elif item.prematch_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", item.prematch_entity_id):
        sub_id = UUID(item.prematch_entity_id)
    for raw in lines:
        if not isinstance(raw, dict):
            continue
        line = DocumentTimesheetLine(
            timesheet_id=timesheet_row.id,
            line_no=int(raw.get("line_no") or 1),
            subunternehmer_id=sub_id,
            subunternehmer_name=str(raw.get("subunternehmer_name") or "").strip() or None,
            datum=_coerce_date(raw.get("datum")),
            baustelle=str(raw.get("baustelle") or "").strip() or None,
            kommt_zeit=_parse_hhmm_time(raw.get("kommt_zeit")),
            geht_zeit=_parse_hhmm_time(raw.get("geht_zeit")),
            abzug_pause=_parse_euro_decimal(raw.get("abzug_pause")),
            stunden_arbeitszeit=_parse_euro_decimal(raw.get("stunden_arbeitszeit")),
            extraction_source=str(raw.get("extraction_source") or "ocr_heuristic").strip() or None,
            confidence=_parse_euro_decimal(raw.get("confidence")),
            raw_text=str(raw.get("raw_text") or "").strip() or None,
        )
        db.add(line)
    db.flush()


def _persist_timesheet_employees(
    db: Session,
    *,
    timesheet_row: DocumentTimesheet,
    employees: list[dict[str, Any]],
) -> None:
    """Write multi-employee Tisoware lines with per-employee subunternehmer_id."""
    if not employees:
        return
    db.execute(
        delete(DocumentTimesheetLine).where(DocumentTimesheetLine.timesheet_id == timesheet_row.id)
    )
    global_line_no = 0
    for emp in employees:
        if not isinstance(emp, dict):
            continue
        emp_entity_id = emp.get("worker_entity_id")
        sub_id = None
        if emp_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", str(emp_entity_id)):
            sub_id = UUID(str(emp_entity_id))
        emp_name = str(emp.get("worker_name") or "").strip() or None
        for raw in (emp.get("lines") or []):
            if not isinstance(raw, dict):
                continue
            global_line_no += 1
            db.add(
                DocumentTimesheetLine(
                    timesheet_id=timesheet_row.id,
                    line_no=global_line_no,
                    subunternehmer_id=sub_id,
                    subunternehmer_name=str(raw.get("subunternehmer_name") or emp_name or "").strip() or None,
                    datum=_coerce_date(raw.get("datum")),
                    baustelle=str(raw.get("baustelle") or "").strip() or None,
                    kommt_zeit=_parse_hhmm_time(raw.get("kommt_zeit")),
                    geht_zeit=_parse_hhmm_time(raw.get("geht_zeit")),
                    abzug_pause=_parse_euro_decimal(raw.get("abzug_pause")),
                    stunden_arbeitszeit=_parse_euro_decimal(raw.get("stunden_arbeitszeit")),
                    extraction_source=str(raw.get("extraction_source") or "tisoware_ocr").strip() or None,
                    confidence=_parse_euro_decimal(raw.get("confidence")),
                    raw_text=str(raw.get("raw_text") or "").strip() or None,
                )
            )
    db.flush()


def _timesheet_field_builder(accepted: dict[str, Any], suggestion: dict[str, Any]) -> dict[str, Any]:
    _ = suggestion
    out: dict[str, Any] = {
        "period_start": accepted.get("period_start"),
        "period_end": accepted.get("period_end"),
        "hours_total": accepted.get("hours_total"),
        "worker_name": accepted.get("worker_name"),
    }
    if accepted.get("document_subtype"):
        out["document_subtype"] = accepted.get("document_subtype")
    for key in ("document_group_id", "page_index", "page_count"):
        if accepted.get(key) is not None:
            out[key] = accepted.get(key)
    return out


def _contract_field_builder(accepted: dict[str, Any], suggestion: dict[str, Any]) -> dict[str, Any]:
    _ = suggestion
    return {
        "contract_number": accepted.get("contract_number"),
        "contract_part": accepted.get("contract_part"),
        "contract_date": accepted.get("contract_date"),
        "contract_until": accepted.get("contract_until"),
        "contract_name": accepted.get("contract_name"),
        "contract_subtype": accepted.get("contract_subtype"),
        "project_number": accepted.get("project_number"),
        "signature_status": accepted.get("signature_status"),
        "signature_source": accepted.get("signature_source"),
        "party_bucket": accepted.get("party_bucket"),
        "value_net_euro": accepted.get("value_net_euro"),
        "value_vat_percent": accepted.get("value_vat_percent"),
        "value_vat_euro": accepted.get("value_vat_euro"),
        "value_gross_euro": accepted.get("value_gross_euro"),
        "mandant_id": accepted.get("mandant_id"),
        "sender_type": accepted.get("sender_type"),
        "sender_reference_id": accepted.get("sender_reference_id"),
    }


def _contract_party_bucket(attachments: list[MailStageAttachment]) -> str | None:
    """Prefer the document-extracted party_bucket: contractors (ASKB->Subunternehmer)
    -> ``subunternehmer``, customers (Kunde->ASKB) -> ``kunde``."""
    for att in attachments or []:
        feats = att.extracted_features or {}
        bucket = str((feats.get("contract_extraction") or {}).get("party_bucket") or "").strip().lower()
        if bucket == "contractors":
            return "subunternehmer"
        if bucket == "customers":
            return "kunde"
    return None


def _contract_storage_bucket(attachments: list[MailStageAttachment], item: MailStageItem) -> str:
    """Storage bucket for the new contracts/{customers,contractors} locations."""
    for att in attachments or []:
        feats = att.extracted_features or {}
        bucket = str((feats.get("contract_extraction") or {}).get("party_bucket") or "").strip().lower()
        if bucket in {"customers", "contractors"}:
            return bucket
    return "contractors" if str(item.entity_kind or "") == "subunternehmer" else "customers"


def _order_field_builder(accepted: dict[str, Any], suggestion: dict[str, Any]) -> dict[str, Any]:
    _ = suggestion
    out: dict[str, Any] = {
        "order_number": accepted.get("order_number"),
        "project_number": accepted.get("project_number"),
        "order_date": accepted.get("order_date"),
        "contract_number": accepted.get("contract_number"),
        "direction": accepted.get("direction"),
        "value_net_euro": accepted.get("value_net_euro"),
        "value_vat_percent": accepted.get("value_vat_percent"),
        "value_vat_euro": accepted.get("value_vat_euro"),
        "value_gross_euro": accepted.get("value_gross_euro"),
        "service_period_start": accepted.get("service_period_start"),
        "service_period_end": accepted.get("service_period_end"),
        "construction_site_id": accepted.get("construction_site_id"),
        "mandant_id": accepted.get("mandant_id"),
        "sender_reference_id": accepted.get("sender_reference_id"),
        "sender_type": accepted.get("sender_type"),
    }
    if accepted.get("notes"):
        out["notes"] = accepted.get("notes")
    return out


def _order_after_upsert(
    db: Session,
    *,
    row: DocumentOrder,
    item: MailStageItem | None = None,
    bucket: str | None = None,
    accepted: dict[str, Any] | None = None,
) -> None:
    """Persist order position lines (delegated to commit_order) then mark the
    SharePoint copy pending — keeps line persistence symmetric with commit_order."""
    lines = (accepted or {}).get("lines")
    if isinstance(lines, list) and lines:
        from app.services.matchers.commit_order import _persist_order_lines

        _persist_order_lines(db, order_row=row, lines=lines)
    _mark_order_sharepoint_pending(db, row=row, item=item, bucket=bucket, accepted=accepted)


def _order_notes_dict(row: DocumentOrder) -> dict[str, Any]:
    raw = str(row.notes or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {"legacy_notes": raw}
    except json.JSONDecodeError:
        return {"legacy_notes": raw}


def _order_notes_write(row: DocumentOrder, patch: dict[str, Any]) -> None:
    meta = _order_notes_dict(row)
    for key, value in patch.items():
        if value is None:
            meta.pop(key, None)
        else:
            meta[key] = value
    row.notes = json.dumps(meta, ensure_ascii=False)


def _order_sharepoint_status(row: DocumentOrder) -> str:
    return str(_order_notes_dict(row).get("sharepoint_copy_status") or "pending")


def _order_sharepoint_retry_due(row: DocumentOrder, *, now: datetime) -> bool:
    meta = _order_notes_dict(row)
    next_retry_raw = meta.get("sharepoint_copy_next_retry_at")
    if not next_retry_raw:
        return True
    try:
        next_retry = datetime.fromisoformat(str(next_retry_raw).replace("Z", "+00:00"))
    except ValueError:
        return True
    if next_retry.tzinfo is None:
        next_retry = next_retry.replace(tzinfo=UTC)
    return next_retry <= now


def _mark_order_sharepoint_pending(
    db: Session,
    *,
    row: DocumentOrder,
    item: MailStageItem | None = None,
    bucket: str | None = None,
    accepted: dict[str, Any] | None = None,
) -> None:
    _ = (db, item, bucket, accepted)
    meta = _order_notes_dict(row)
    if str(meta.get("sharepoint_copy_status") or "") == "done" and str(meta.get("sharepoint_item_id") or "").strip():
        return
    _order_notes_write(
        row,
        {
            "sharepoint_copy_status": "pending",
            "sharepoint_copy_next_retry_at": None,
            "sharepoint_copy_last_error": None,
        },
    )


def _build_order_preferred_name(
    db: Session,
    *,
    item: MailStageItem,
    attachment: MailStageAttachment,
    accepted: dict[str, Any],
    suggestion: dict[str, Any],
    bucket: str,
) -> str:
    order_number = accepted.get("order_number")
    order_date = accepted.get("order_date")
    if bucket == "subunternehmer":
        entity_name = resolve_subcontractor_name(
            db,
            entity_id=str(item.prematch_entity_id) if item.prematch_entity_id else None,
            fallback=(suggestion or {}).get("recipient_name")
            or (suggestion or {}).get("recipient_company")
            or item.prematch_label,
        )
    else:
        entity_name = resolve_customer_name(
            db,
            entity_kind=item.entity_kind,
            entity_id=str(item.prematch_entity_id) if item.prematch_entity_id else None,
            fallback=(suggestion or {}).get("sender_company")
            or (suggestion or {}).get("sender_name")
            or item.prematch_label
            or item.sender_name,
        )
    return build_order_filename(
        bucket=bucket,
        order_date=order_date,
        order_number=str(order_number) if order_number else None,
        entity_name=entity_name,
        attachment_name=attachment.attachment_name,
    )


def _sharepoint_order_customer_target(
    *,
    year: int,
    customer_folder_name: str,
    db: Session | None = None,
) -> tuple[str, str]:
    client = SharePointClient()
    root_url = (
        get_sharepoint_url(db, ort="sharepoint_order_customer")
        or str(settings.sharepoint_order_customer_url or "").strip()
    )
    if not root_url:
        raise SharePointError("sharepoint order customer url missing")
    root = client.resolve_shared_folder(root_url)
    if not root.drive_id or not root.id:
        raise SharePointError("sharepoint order customer root could not be resolved")
    year_folder = client.ensure_child_folder(str(root.drive_id), str(root.id), str(int(year)))
    customer_folder = client.ensure_child_folder(str(root.drive_id), str(year_folder.id), customer_folder_name)
    return str(root.drive_id), str(customer_folder.id)


def _sharepoint_order_subcontractor_target(
    db: Session,
    *,
    contractor: Contractor,
) -> tuple[str, str]:
    client = SharePointClient()
    root_url = (
        get_sharepoint_url(db, ort="sharepoint_order_subcontractor")
        or str(settings.sharepoint_order_subcontractor_url or settings.sharepoint_import_default_url or "").strip()
    )
    if not root_url:
        raise SharePointError("sharepoint order subcontractor url missing")
    root = client.resolve_shared_folder(root_url)
    if not root.drive_id or not root.id:
        raise SharePointError("sharepoint order subcontractor root could not be resolved")
    folder_name = sharepoint_folder_name_for_contractor(contractor)
    contractor_folder = client.ensure_child_folder(str(root.drive_id), str(root.id), folder_name)
    orders_folder = client.ensure_child_folder(str(root.drive_id), str(contractor_folder.id), "bestellungen")
    return str(root.drive_id), str(orders_folder.id)


def _try_sharepoint_copy_for_order_row(
    db: Session,
    *,
    order: DocumentOrder,
) -> bool:
    path = Path(str(order.file_path or ""))
    if not path.exists():
        _order_notes_write(
            order,
            {
                "sharepoint_copy_status": "failed",
                "sharepoint_copy_last_error": "local_file_missing",
                "sharepoint_copy_next_retry_at": (datetime.now(UTC) + timedelta(minutes=15)).isoformat(),
                "sharepoint_copy_attempts": int(_order_notes_dict(order).get("sharepoint_copy_attempts") or 0) + 1,
            },
        )
        return False
    meta = _order_notes_dict(order)
    if str(meta.get("sharepoint_copy_status") or "") == "done" and str(meta.get("sharepoint_item_id") or "").strip():
        return True
    file_name = str(order.new_filename or order.original_filename or path.name).strip() or path.name
    local_size = path.stat().st_size
    content_hash_short = str(order.content_hash or "").strip()[:8]
    sender_type = str(order.sender_type or "").strip().lower()
    try:
        if sender_type == "subunternehmer" and order.sender_reference_id:
            try:
                contractor = db.get(Contractor, UUID(str(order.sender_reference_id)))
            except ValueError:
                contractor = None
            if contractor is None or contractor.deleted_at is not None:
                raise SharePointError("contractor_missing")
            drive_id, folder_id = _sharepoint_order_subcontractor_target(db, contractor=contractor)
        else:
            customer_name = resolve_customer_name(
                db,
                entity_kind="kunde" if sender_type == "kunde" else order.sender_type,
                entity_id=str(order.sender_reference_id) if order.sender_reference_id else None,
                fallback=meta.get("entity_display_name") or "unbekannt",
            )
            year = int(order.order_date.year) if order.order_date else datetime.now(UTC).year
            drive_id, folder_id = _sharepoint_order_customer_target(
                year=year,
                customer_folder_name=customer_folder_name_no_spaces(customer_name),
            )
        client = SharePointClient()
        existing = client.find_child_by_name(drive_id, folder_id, file_name)
        if existing is not None and not existing.is_folder:
            if existing.size is None or int(existing.size) == int(local_size):
                _order_notes_write(
                    order,
                    {
                        "sharepoint_item_id": existing.id,
                        "sharepoint_web_url": existing.web_url,
                        "sharepoint_copy_status": "done",
                        "sharepoint_copy_last_error": None,
                        "sharepoint_copy_next_retry_at": None,
                        "sharepoint_copy_attempts": int(meta.get("sharepoint_copy_attempts") or 0) + 1,
                    },
                )
                return True
            stem = Path(file_name).stem
            suffix = Path(file_name).suffix or ".pdf"
            file_name = f"{stem}_{content_hash_short or 'hash'}{suffix}"
            order.new_filename = file_name
        uploaded = client.upload_file_to_folder(
            drive_id=drive_id,
            parent_item_id=folder_id,
            file_name=file_name,
            content=path.read_bytes(),
        )
        _order_notes_write(
            order,
            {
                "sharepoint_item_id": uploaded.id,
                "sharepoint_web_url": uploaded.web_url,
                "sharepoint_copy_status": "done",
                "sharepoint_copy_last_error": None,
                "sharepoint_copy_next_retry_at": None,
                "sharepoint_copy_attempts": int(meta.get("sharepoint_copy_attempts") or 0) + 1,
            },
        )
        return True
    except Exception as exc:  # noqa: BLE001
        _order_notes_write(
            order,
            {
                "sharepoint_copy_status": "failed",
                "sharepoint_copy_last_error": str(exc)[:600],
                "sharepoint_copy_next_retry_at": (datetime.now(UTC) + timedelta(minutes=15)).isoformat(),
                "sharepoint_copy_attempts": int(meta.get("sharepoint_copy_attempts") or 0) + 1,
            },
        )
        logger.warning("sharepoint order copy failed order_id=%s reason=%s", str(order.id), str(exc)[:240])
        return False


def process_pending_sharepoint_order_copies(
    db: Session,
    *,
    limit: int = 25,
) -> dict[str, int]:
    now = datetime.now(UTC)
    per_source_limit = max(1, min(int(limit), 200))
    rows = db.execute(
        select(DocumentOrder)
        .where(
            DocumentOrder.deleted_at.is_(None),
            DocumentOrder.file_path.is_not(None),
        )
        .order_by(DocumentOrder.updated_at.asc())
        .limit(per_source_limit * 3)
    ).scalars().all()
    processed = 0
    failed = 0
    queued = 0
    for row in rows:
        status = _order_sharepoint_status(row)
        if status not in {"pending", "failed", ""}:
            continue
        if status == "failed" and not _order_sharepoint_retry_due(row, now=now):
            continue
        queued += 1
        if _try_sharepoint_copy_for_order_row(db, order=row):
            processed += 1
        else:
            failed += 1
        if queued >= per_source_limit:
            break
    if processed or failed:
        db.flush()
    return {"processed": processed, "failed": failed, "queued": queued}


# --- Contracts SharePoint copy pipeline (mirrors orders; deferred background copy) ---

def _contract_notes_dict(row: DocumentContract) -> dict[str, Any]:
    raw = str(row.notes or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {"legacy_notes": raw}
    except json.JSONDecodeError:
        return {"legacy_notes": raw}


def _contract_notes_write(row: DocumentContract, patch: dict[str, Any]) -> None:
    meta = _contract_notes_dict(row)
    for key, value in patch.items():
        if value is None:
            meta.pop(key, None)
        else:
            meta[key] = value
    row.notes = json.dumps(meta, ensure_ascii=False)


def _contract_sharepoint_status(row: DocumentContract) -> str:
    return str(_contract_notes_dict(row).get("sharepoint_copy_status") or "pending")


def _contract_sharepoint_retry_due(row: DocumentContract, *, now: datetime) -> bool:
    meta = _contract_notes_dict(row)
    next_retry_raw = meta.get("sharepoint_copy_next_retry_at")
    if not next_retry_raw:
        return True
    try:
        next_retry = datetime.fromisoformat(str(next_retry_raw).replace("Z", "+00:00"))
    except ValueError:
        return True
    if next_retry.tzinfo is None:
        next_retry = next_retry.replace(tzinfo=UTC)
    return next_retry <= now


def _mark_contract_sharepoint_pending(
    db: Session,
    *,
    row: DocumentContract,
    item: MailStageItem | None = None,
    bucket: str | None = None,
    accepted: dict[str, Any] | None = None,
) -> None:
    _ = (db, item, bucket, accepted)
    meta = _contract_notes_dict(row)
    if str(meta.get("sharepoint_copy_status") or "") == "done" and str(meta.get("sharepoint_item_id") or "").strip():
        return
    _contract_notes_write(
        row,
        {
            "sharepoint_copy_status": "pending",
            "sharepoint_copy_next_retry_at": None,
            "sharepoint_copy_last_error": None,
        },
    )


# Mapping from contract_subtype → Sharepoint subfolder name under {year}/{customer}/
_CONTRACT_SP_SUBTYPE_FOLDER: dict[str, str] = {
    "werkvertrag": "Werkvertrag",
    "workpackage": "Bestellungen",
    "equipmentliste": "Anhaenge",
    "ehs_terms": "EHS",
    "nda": "NDA",
    "rahmenvertrag": "Rahmenvertrag",
    "contract_amendment": "Nachtraege",
    "agb_subcontractor": "AGB",
}


def _sharepoint_contract_customer_target(
    db: Session,
    *,
    year: int,
    customer_folder_name: str,
    contract_subtype: str | None = None,
) -> tuple[str, str]:
    client = SharePointClient()
    root_url = (
        get_sharepoint_url(db, ort="sharepoint_contract_customer")
        or str(settings.sharepoint_contract_customer_url or settings.sharepoint_import_default_url or "").strip()
    )
    if not root_url:
        raise SharePointError("sharepoint contract customer url missing")
    root = client.resolve_shared_folder(root_url)
    if not root.drive_id or not root.id:
        raise SharePointError("sharepoint contract customer root could not be resolved")
    year_folder = client.ensure_child_folder(str(root.drive_id), str(root.id), str(int(year)))
    customer_folder = client.ensure_child_folder(str(root.drive_id), str(year_folder.id), customer_folder_name)
    if contract_subtype:
        subtype_folder_name = _CONTRACT_SP_SUBTYPE_FOLDER.get(
            str(contract_subtype).strip().lower(),
            str(contract_subtype).replace("_", " ").title(),
        )
        subtype_folder = client.ensure_child_folder(str(root.drive_id), str(customer_folder.id), subtype_folder_name)
        return str(root.drive_id), str(subtype_folder.id)
    return str(root.drive_id), str(customer_folder.id)


def _sharepoint_contract_subcontractor_target(
    db: Session,
    *,
    contractor: Contractor,
) -> tuple[str, str]:
    client = SharePointClient()
    root_url = (
        get_sharepoint_url(db, ort="sharepoint_contract_subcontractor")
        or str(settings.sharepoint_contract_subcontractor_url or settings.sharepoint_import_default_url or "").strip()
    )
    if not root_url:
        raise SharePointError("sharepoint contract subcontractor url missing")
    root = client.resolve_shared_folder(root_url)
    if not root.drive_id or not root.id:
        raise SharePointError("sharepoint contract subcontractor root could not be resolved")
    folder_name = sharepoint_folder_name_for_contractor(contractor)
    contractor_folder = client.ensure_child_folder(str(root.drive_id), str(root.id), folder_name)
    contracts_folder = client.ensure_child_folder(str(root.drive_id), str(contractor_folder.id), "vertraege")
    return str(root.drive_id), str(contracts_folder.id)


def _try_sharepoint_copy_for_contract_row(
    db: Session,
    *,
    contract: DocumentContract,
) -> bool:
    path = Path(str(contract.file_path or ""))
    if not path.exists():
        _contract_notes_write(
            contract,
            {
                "sharepoint_copy_status": "failed",
                "sharepoint_copy_last_error": "local_file_missing",
                "sharepoint_copy_next_retry_at": (datetime.now(UTC) + timedelta(minutes=15)).isoformat(),
                "sharepoint_copy_attempts": int(_contract_notes_dict(contract).get("sharepoint_copy_attempts") or 0) + 1,
            },
        )
        return False
    meta = _contract_notes_dict(contract)
    if str(meta.get("sharepoint_copy_status") or "") == "done" and str(meta.get("sharepoint_item_id") or "").strip():
        return True
    file_name = str(contract.new_filename or contract.original_filename or path.name).strip() or path.name
    local_size = path.stat().st_size
    content_hash_short = str(contract.content_hash or "").strip()[:8]
    party_bucket = str(contract.party_bucket or "").strip().lower()
    sender_type = str(contract.sender_type or "").strip().lower()
    is_contractor = party_bucket == "contractors" or sender_type == "subunternehmer"
    try:
        if is_contractor and contract.sender_reference_id:
            try:
                contractor = db.get(Contractor, UUID(str(contract.sender_reference_id)))
            except ValueError:
                contractor = None
            if contractor is None or contractor.deleted_at is not None:
                raise SharePointError("contractor_missing")
            drive_id, folder_id = _sharepoint_contract_subcontractor_target(db, contractor=contractor)
        else:
            customer_name = resolve_contract_customer_name(
                db,
                entity_id=str(contract.sender_reference_id) if contract.sender_reference_id else None,
                fallback=str(meta.get("entity_display_name") or "unbekannt"),
            )
            year = int(contract.contract_date.year) if contract.contract_date else datetime.now(UTC).year
            drive_id, folder_id = _sharepoint_contract_customer_target(
                db,
                year=year,
                customer_folder_name=customer_folder_name_no_spaces(customer_name),
                contract_subtype=getattr(contract, "contract_subtype", None),
            )
        client = SharePointClient()
        existing = client.find_child_by_name(drive_id, folder_id, file_name)
        if existing is not None and not existing.is_folder:
            if existing.size is None or int(existing.size) == int(local_size):
                _contract_notes_write(
                    contract,
                    {
                        "sharepoint_item_id": existing.id,
                        "sharepoint_web_url": existing.web_url,
                        "sharepoint_copy_status": "done",
                        "sharepoint_copy_last_error": None,
                        "sharepoint_copy_next_retry_at": None,
                        "sharepoint_copy_attempts": int(meta.get("sharepoint_copy_attempts") or 0) + 1,
                    },
                )
                return True
            stem = Path(file_name).stem
            suffix = Path(file_name).suffix or ".pdf"
            file_name = f"{stem}_{content_hash_short or 'hash'}{suffix}"
            contract.new_filename = file_name
        uploaded = client.upload_file_to_folder(
            drive_id=drive_id,
            parent_item_id=folder_id,
            file_name=file_name,
            content=path.read_bytes(),
        )
        _contract_notes_write(
            contract,
            {
                "sharepoint_item_id": uploaded.id,
                "sharepoint_web_url": uploaded.web_url,
                "sharepoint_copy_status": "done",
                "sharepoint_copy_last_error": None,
                "sharepoint_copy_next_retry_at": None,
                "sharepoint_copy_attempts": int(meta.get("sharepoint_copy_attempts") or 0) + 1,
            },
        )
        return True
    except Exception as exc:  # noqa: BLE001
        _contract_notes_write(
            contract,
            {
                "sharepoint_copy_status": "failed",
                "sharepoint_copy_last_error": str(exc)[:600],
                "sharepoint_copy_next_retry_at": (datetime.now(UTC) + timedelta(minutes=15)).isoformat(),
                "sharepoint_copy_attempts": int(meta.get("sharepoint_copy_attempts") or 0) + 1,
            },
        )
        logger.warning("sharepoint contract copy failed contract_id=%s reason=%s", str(contract.id), str(exc)[:240])
        return False


def process_pending_sharepoint_contract_copies(
    db: Session,
    *,
    limit: int = 25,
) -> dict[str, int]:
    now = datetime.now(UTC)
    per_source_limit = max(1, min(int(limit), 200))
    rows = db.execute(
        select(DocumentContract)
        .where(
            DocumentContract.deleted_at.is_(None),
            DocumentContract.file_path.is_not(None),
        )
        .order_by(DocumentContract.updated_at.asc())
        .limit(per_source_limit * 3)
    ).scalars().all()
    processed = 0
    failed = 0
    queued = 0
    for row in rows:
        status = _contract_sharepoint_status(row)
        if status not in {"pending", "failed", ""}:
            continue
        if status == "failed" and not _contract_sharepoint_retry_due(row, now=now):
            continue
        queued += 1
        if _try_sharepoint_copy_for_contract_row(db, contract=row):
            processed += 1
        else:
            failed += 1
        if queued >= per_source_limit:
            break
    if processed or failed:
        db.flush()
    return {"processed": processed, "failed": failed, "queued": queued}


def _sync_timesheet_documents_from_stage_item(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
) -> None:
    bucket = (
        "kunde"
        if _effective_doc_type_code(item.classification_type) == "customer_timesheet"
        else "subunternehmer"
    )
    _sync_typed_storage_documents_from_stage_item(
        db,
        item=item,
        attachments=attachments,
        expected_codes={"subcontractor_timesheet", "customer_timesheet", "stundenzettel"},
        storage_table="documents_timesheets",
        upsert_fn=document_typed_storage.upsert_timesheet_by_storage_payload,
        category="stundenzettel",
        bucket=bucket,
        field_builder=_timesheet_field_builder,
    )
    effective_code = _effective_doc_type_code(item.classification_type)
    if effective_code not in {"subcontractor_timesheet", "customer_timesheet", "stundenzettel"}:
        return
    doc_type_code = CLASSIFICATION_TO_DOC_TYPE.get(item.classification_type) or effective_code
    for att in attachments:
        accepted = _attachment_matcher_accepted_fields(item=item, att=att, doc_type_code=doc_type_code or effective_code, db=db)
        lines = accepted.get("lines")
        if not isinstance(lines, list) or not lines:
            continue
        row = db.execute(
            select(DocumentTimesheet)
            .where(
                DocumentTimesheet.content_hash == att.file_hash,
                DocumentTimesheet.deleted_at.is_(None),
            )
            .order_by(DocumentTimesheet.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if row is not None:
            if accepted.get("document_subtype") and not row.document_subtype:
                row.document_subtype = str(accepted.get("document_subtype"))
            employees = accepted.get("employees")
            if isinstance(employees, list) and employees:
                _persist_timesheet_employees(db, timesheet_row=row, employees=employees)
            else:
                _persist_timesheet_lines(
                    db,
                    timesheet_row=row,
                    lines=lines,
                    item=item,
                    worker_entity_id=accepted.get("worker_entity_id"),
                )
    if item.entity_kind == "subunternehmer" and item.prematch_entity_id:
        from app.services import invoice_commit_resolution

        invoice_commit_resolution.recompute_invoices_for_timesheet_commit(
            db,
            sender_reference_id=item.prematch_entity_id,
            period_start=None,
            period_end=None,
        )


def _build_contract_preferred_name(
    db: Session,
    *,
    item: MailStageItem,
    attachment: MailStageAttachment,
    accepted: dict[str, Any],
    suggestion: dict[str, Any],
    bucket: str,
) -> str:
    if bucket == "contractors":
        partner = resolve_contract_contractor_name(
            db,
            entity_id=str(item.prematch_entity_id) if item.prematch_entity_id else None,
            fallback=accepted.get("auftragnehmer_company")
            or (suggestion or {}).get("recipient_company")
            or item.prematch_label,
        )
    else:
        partner = resolve_contract_customer_name(
            db,
            entity_id=str(item.prematch_entity_id) if item.prematch_entity_id else None,
            fallback=accepted.get("auftraggeber_company")
            or (suggestion or {}).get("sender_company")
            or item.prematch_label
            or item.sender_name,
        )
    return build_contract_filename(
        contract_subtype=accepted.get("contract_subtype"),
        contract_date=accepted.get("contract_date"),
        partner_name=partner,
        attachment_name=attachment.attachment_name,
    )


def _sync_contract_documents_from_stage_item(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
) -> None:
    # Direction-aware bucket first (document SoT), entity-kind as fallback.
    bucket = _contract_storage_bucket(attachments, item)
    _sync_typed_storage_documents_from_stage_item(
        db,
        item=item,
        attachments=attachments,
        expected_codes=set(CONTRACT_DOC_TYPE_CODES),
        storage_table="documents_contracts",
        upsert_fn=document_typed_storage.upsert_contract_by_storage_payload,
        category="contracts",
        bucket=bucket,
        field_builder=_contract_field_builder,
        preferred_name_builder=_build_contract_preferred_name,
        after_upsert=_mark_contract_sharepoint_pending,
    )


def _order_direction_bucket(attachments: list[MailStageAttachment]) -> str | None:
    """Prefer the document-extracted direction for the storage bucket:
    received (Kunde -> ASKB) -> ``kunde``, sent (ASKB -> Subunternehmer) -> ``subunternehmer``."""
    for att in attachments or []:
        feats = att.extracted_features or {}
        direction = str((feats.get("order_extraction") or {}).get("direction") or "").strip().lower()
        if direction == "received":
            return "kunde"
        if direction == "sent":
            return "subunternehmer"
    return None


def _sync_order_documents_from_stage_item(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
) -> None:
    # Direction-aware bucket first (document SoT), entity-kind as fallback.
    bucket = _order_direction_bucket(attachments) or order_bucket_for_entity_kind(item.entity_kind)
    _sync_typed_storage_documents_from_stage_item(
        db,
        item=item,
        attachments=attachments,
        expected_codes={"purchase_order"},
        storage_table="documents_orders",
        upsert_fn=document_typed_storage.upsert_order_by_storage_payload,
        category="bestellungen",
        bucket=bucket,
        field_builder=_order_field_builder,
        preferred_name_builder=_build_order_preferred_name,
        after_upsert=_order_after_upsert,
    )


def _bank_statement_field_builder(accepted: dict[str, Any], suggestion: dict[str, Any]) -> dict[str, Any]:
    _ = suggestion
    return {
        "period_start": accepted.get("period_start"),
        "period_end": accepted.get("period_end"),
        "iban": accepted.get("iban"),
        "bank_id": accepted.get("bank_id"),
        "bank_name": accepted.get("bank_name"),
        "mandant_id": accepted.get("mandant_id"),
    }


def _bank_statement_notes_dict(row: DocumentBankStatement) -> dict[str, Any]:
    raw = str(row.notes or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {"legacy_notes": raw}
    except json.JSONDecodeError:
        return {"legacy_notes": raw}


def _bank_statement_notes_write(row: DocumentBankStatement, patch: dict[str, Any]) -> None:
    meta = _bank_statement_notes_dict(row)
    for key, value in patch.items():
        if value is None:
            meta.pop(key, None)
        else:
            meta[key] = value
    row.notes = json.dumps(meta, ensure_ascii=False)


def _bank_statement_sharepoint_status(row: DocumentBankStatement) -> str:
    return str(_bank_statement_notes_dict(row).get("sharepoint_copy_status") or "pending")


def _bank_statement_sharepoint_retry_due(row: DocumentBankStatement, *, now: datetime) -> bool:
    meta = _bank_statement_notes_dict(row)
    next_retry_raw = meta.get("sharepoint_copy_next_retry_at")
    if not next_retry_raw:
        return True
    try:
        next_retry = datetime.fromisoformat(str(next_retry_raw).replace("Z", "+00:00"))
    except ValueError:
        return True
    if next_retry.tzinfo is None:
        next_retry = next_retry.replace(tzinfo=UTC)
    return next_retry <= now


def _mark_bank_statement_sharepoint_pending(
    db: Session,
    *,
    row: DocumentBankStatement,
    item: MailStageItem | None = None,
    bucket: str | None = None,
    accepted: dict[str, Any] | None = None,
) -> None:
    _ = (db, item, bucket, accepted)
    meta = _bank_statement_notes_dict(row)
    if str(meta.get("sharepoint_copy_status") or "") == "done" and str(meta.get("sharepoint_item_id") or "").strip():
        return
    _bank_statement_notes_write(
        row,
        {
            "sharepoint_copy_status": "pending",
            "sharepoint_copy_next_retry_at": None,
            "sharepoint_copy_last_error": None,
        },
    )


def _resolve_mandant_company_name(db: Session, *, mandant_id: str | None, fallback: str | None = None) -> str:
    if mandant_id:
        try:
            row = db.get(Mandant, UUID(str(mandant_id)))
        except ValueError:
            row = None
        if row and row.deleted_at is None and row.company_name:
            return str(row.company_name)
    return str(fallback or "unbekannt")


def _build_bank_statement_preferred_name(
    db: Session,
    *,
    item: MailStageItem,
    attachment: MailStageAttachment,
    accepted: dict[str, Any],
    suggestion: dict[str, Any],
    bucket: str,
) -> str:
    _ = (item, suggestion, bucket)
    mandant_name = _resolve_mandant_company_name(
        db,
        mandant_id=accepted.get("mandant_id"),
        fallback=item.prematch_label,
    )
    return build_bank_statement_filename(
        period_start=accepted.get("period_start"),
        period_end=accepted.get("period_end"),
        bank_name=accepted.get("bank_name"),
        mandant_name=mandant_name,
        attachment_name=attachment.attachment_name,
    )


def _sharepoint_bank_statement_target(*, mandant_folder: str, db: Session | None = None) -> tuple[str, str]:
    client = SharePointClient()
    root_url = (
        get_sharepoint_url(db, ort="sharepoint_bank_statement")
        or str(settings.sharepoint_bank_statement_url or "").strip()
    )
    if not root_url:
        raise SharePointError("sharepoint bank statement url missing")
    root = client.resolve_shared_folder(root_url)
    if not root.drive_id or not root.id:
        raise SharePointError("sharepoint bank statement root could not be resolved")
    folder = client.ensure_child_folder(str(root.drive_id), str(root.id), mandant_folder)
    return str(root.drive_id), str(folder.id)


def _try_sharepoint_copy_for_bank_statement_row(
    db: Session,
    *,
    statement: DocumentBankStatement,
) -> bool:
    path = Path(str(statement.file_path or ""))
    if not path.exists():
        _bank_statement_notes_write(
            statement,
            {
                "sharepoint_copy_status": "failed",
                "sharepoint_copy_last_error": "local_file_missing",
                "sharepoint_copy_next_retry_at": (datetime.now(UTC) + timedelta(minutes=15)).isoformat(),
                "sharepoint_copy_attempts": int(_bank_statement_notes_dict(statement).get("sharepoint_copy_attempts") or 0) + 1,
            },
        )
        return False
    meta = _bank_statement_notes_dict(statement)
    if str(meta.get("sharepoint_copy_status") or "") == "done" and str(meta.get("sharepoint_item_id") or "").strip():
        return True
    file_name = str(statement.new_filename or statement.original_filename or path.name).strip() or path.name
    local_size = path.stat().st_size
    content_hash_short = str(statement.content_hash or "").strip()[:8]
    mandant_name = _resolve_mandant_company_name(
        db,
        mandant_id=str(statement.mandant_id) if statement.mandant_id else None,
    )
    try:
        drive_id, folder_id = _sharepoint_bank_statement_target(mandant_folder=mandant_folder_name(mandant_name))
        client = SharePointClient()
        existing = client.find_child_by_name(drive_id, folder_id, file_name)
        if existing is not None and not existing.is_folder:
            if existing.size is None or int(existing.size) == int(local_size):
                _bank_statement_notes_write(
                    statement,
                    {
                        "sharepoint_item_id": existing.id,
                        "sharepoint_web_url": existing.web_url,
                        "sharepoint_copy_status": "done",
                        "sharepoint_copy_last_error": None,
                        "sharepoint_copy_next_retry_at": None,
                        "sharepoint_copy_attempts": int(meta.get("sharepoint_copy_attempts") or 0) + 1,
                    },
                )
                return True
            stem = Path(file_name).stem
            suffix = Path(file_name).suffix or ".pdf"
            file_name = f"{stem}_{content_hash_short or 'hash'}{suffix}"
            statement.new_filename = file_name
        uploaded = client.upload_file_to_folder(
            drive_id=drive_id,
            parent_item_id=folder_id,
            file_name=file_name,
            content=path.read_bytes(),
        )
        _bank_statement_notes_write(
            statement,
            {
                "sharepoint_item_id": uploaded.id,
                "sharepoint_web_url": uploaded.web_url,
                "sharepoint_copy_status": "done",
                "sharepoint_copy_last_error": None,
                "sharepoint_copy_next_retry_at": None,
                "sharepoint_copy_attempts": int(meta.get("sharepoint_copy_attempts") or 0) + 1,
            },
        )
        return True
    except Exception as exc:  # noqa: BLE001
        _bank_statement_notes_write(
            statement,
            {
                "sharepoint_copy_status": "failed",
                "sharepoint_copy_last_error": str(exc)[:600],
                "sharepoint_copy_next_retry_at": (datetime.now(UTC) + timedelta(minutes=15)).isoformat(),
                "sharepoint_copy_attempts": int(meta.get("sharepoint_copy_attempts") or 0) + 1,
            },
        )
        logger.warning(
            "sharepoint bank statement copy failed statement_id=%s reason=%s",
            str(statement.id),
            str(exc)[:240],
        )
        return False


def process_pending_sharepoint_bank_statement_copies(
    db: Session,
    *,
    limit: int = 25,
) -> dict[str, int]:
    now = datetime.now(UTC)
    per_source_limit = max(1, min(int(limit), 200))
    rows = db.execute(
        select(DocumentBankStatement)
        .where(
            DocumentBankStatement.deleted_at.is_(None),
            DocumentBankStatement.file_path.is_not(None),
        )
        .order_by(DocumentBankStatement.updated_at.asc())
        .limit(per_source_limit * 3)
    ).scalars().all()
    processed = 0
    failed = 0
    queued = 0
    for row in rows:
        status = _bank_statement_sharepoint_status(row)
        if status not in {"pending", "failed", ""}:
            continue
        if status == "failed" and not _bank_statement_sharepoint_retry_due(row, now=now):
            continue
        queued += 1
        if _try_sharepoint_copy_for_bank_statement_row(db, statement=row):
            processed += 1
        else:
            failed += 1
        if queued >= per_source_limit:
            break
    if processed or failed:
        db.flush()
    return {"processed": processed, "failed": failed, "queued": queued}


def _sync_bank_statement_documents_from_stage_item(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
) -> None:
    _sync_typed_storage_documents_from_stage_item(
        db,
        item=item,
        attachments=attachments,
        expected_codes={"bank_statement"},
        storage_table="documents_bank_statements",
        upsert_fn=document_typed_storage.upsert_bank_statement_by_storage_payload,
        category="kontoauszuege",
        bucket="",
        field_builder=_bank_statement_field_builder,
        preferred_name_builder=_build_bank_statement_preferred_name,
        after_upsert=_mark_bank_statement_sharepoint_pending,
    )


def _attachment_mime_type(attachment: MailStageAttachment) -> str:
    name = str(attachment.attachment_name or "").lower()
    mime = str(attachment.mime_type or "").lower()
    if name.endswith(".pdf") or mime == "application/pdf":
        return "application/pdf"
    return attachment.mime_type or "application/octet-stream"


def _maybe_upload_contractor_scheine_to_sharepoint(
    db: Session,
    *,
    document: Document,
    owner_id: UUID | None,
    document_type_id: UUID | None,
) -> None:
    if owner_id is None or document.owner_kind != OwnerKind.contractor.value:
        return
    contractor = db.get(Contractor, owner_id)
    if contractor is None or contractor.deleted_at is not None:
        return
    dtype = db.get(DocumentType, document_type_id or document.document_type_id)
    if dtype is None:
        return
    try:
        upload_scheine_document_to_sharepoint(db, document=document, contractor=contractor, document_type=dtype)
    except Exception as exc:  # noqa: BLE001
        logger.warning("scheine sharepoint upload skipped document_id=%s: %s", document.id, exc)


def _resolve_scheine_commit_user_fields(
    att: MailStageAttachment,
    *,
    item: MailStageItem,
    decision: Any,
) -> dict[str, Any]:
    """Merge scheine commit fields: decision → preview → typed_extraction → manual override."""
    features = dict(att.extracted_features or {})
    manual = _normalize_document_meta(features.get("document_meta_manual") or {})
    typed_extract = features.get("typed_extraction") if isinstance(features.get("typed_extraction"), dict) else {}
    typed_fields = typed_extract.get("fields") if isinstance(typed_extract, dict) else {}
    cached_document = dict(features.get("document_preview_cached") or {})
    preview_prefill = dict(cached_document.get("prefill") or {})
    if not preview_prefill:
        try:
            preview_prefill = dict(build_attachment_document_preview(item, att).get("prefill") or {})
        except Exception:
            preview_prefill = {}

    accepted = dict(getattr(decision, "accepted_fields", None) or {})
    merged: dict[str, Any] = {}
    for source in (accepted, preview_prefill, typed_fields if isinstance(typed_fields, dict) else {}, features, manual):
        for key, value in dict(source or {}).items():
            if value is None:
                continue
            text = str(value).strip()
            if text:
                merged[key] = text
    if merged.get("schein_number") and not merged.get("document_number"):
        merged["document_number"] = merged["schein_number"]
    if merged.get("expiry_date") and not merged.get("valid_until"):
        merged["valid_until"] = merged["expiry_date"]
    return _normalize_document_meta(merged)


def _sync_scheine_attachment_from_stage_item(
    db: Session,
    *,
    item: MailStageItem,
    att: MailStageAttachment,
    owner_kind: str,
    owner_id: UUID | None,
) -> None:
    storage_table = _resolve_commit_storage_table(db, "other_proof", item.entity_kind)
    from app.services.doc_type_registry import is_suscheine_storage_table

    if not is_suscheine_storage_table(storage_table):
        return
    features = dict(att.extracted_features or {})
    candidates = dict(features.get("classification_candidates") or {})
    manual_lock = bool(candidates.get("manual_override"))
    hint = str(_attachment_classification_code(att, item) or "").strip()
    att_code = _effective_doc_type_code(hint)
    if att_code not in SU_SCHEINE_DOC_CODES:
        att_code = "other_proof"
    decision = evaluate_for_doctype(
        InputContext(
            doc_type_code=att_code,
            text_original=str(features.get("invoices_text_original") or att.ocr_text or ""),
            text_german=str(features.get("invoice_text_german") or features.get("translation_text_de") or att.ocr_text or ""),
            attachment_filename=att.attachment_name,
            sender_email=item.sender_email,
            prematch_entity_kind=item.entity_kind,
            prematch_entity_id=str(item.prematch_entity_id) if item.prematch_entity_id else None,
            extracted_features=features,
        ),
        db=db,
    )
    meta = _resolve_scheine_commit_user_fields(att, item=item, decision=decision)
    commit_path = _copy_stage_attachment_for_commit(item, att, doc_type_code=att_code)
    if commit_path is None or not commit_path.exists():
        logger.warning(
            "skip_scheine_commit attachment=%s item=%s reason=missing_commit_file",
            att.id,
            item.id,
        )
        return
    result = commit_for_doctype(
        db,
        doc_type_code=att_code,
        decision=decision,
        target=CommitTarget(
            scope="stage",
            owner_kind=owner_kind,
            owner_id=owner_id,
            file_path=str(commit_path),
            original_filename=att.attachment_name,
            mime_type=_attachment_mime_type(att),
            size_bytes=att.size_bytes,
            content_hash=att.file_hash,
            ocr_text=att.ocr_text,
            source=DocumentSource.email.value,
            notes=str(meta.get("notes") or "").strip() or None,
            stage_item=item,
            stage_attachment=att,
            extra={"user_fields": meta, "manual_doc_type_lock": manual_lock},
        ),
        user_fields=meta,
    )
    if result.document_id:
        existing_doc = db.get(Document, result.document_id)
        if existing_doc is not None:
            _maybe_upload_contractor_scheine_to_sharepoint(
                db,
                document=existing_doc,
                owner_id=owner_id,
                document_type_id=existing_doc.document_type_id,
            )


_ENTITY_KIND_TO_OTHER_OWNER_KIND = {
    "lieferant": OwnerKind.supplier.value,
    "subunternehmer": OwnerKind.contractor.value,
    "kunde": OwnerKind.customer.value,
}


def _other_document_category_path(db: Session, document: DocumentOther) -> str:
    """Materialized slug path of the document's category, or 'unkategorisiert'."""
    cid = getattr(document, "category_id", None)
    if cid:
        cat = db.get(DocumentCategory, cid)
        if cat is not None and str(getattr(cat, "path", "") or "").strip():
            return str(cat.path).strip("/")
    return "unkategorisiert"


def _other_document_year(document: DocumentOther) -> int:
    if document.document_modified_date is not None:
        return int(document.document_modified_date.year)
    return int(datetime.now(UTC).year)


def _place_other_document_locally(db: Session, document: DocumentOther) -> None:
    """Move a committed 'andere' document into
    ``{datastore}/anderedokumente/{category_path}/{year}/`` and update file_path.
    """
    src = Path(str(document.file_path or ""))
    if not src.exists():
        return
    category_path = _other_document_category_path(db, document)
    year = _other_document_year(document)
    try:
        target_dir = resolve_storage_directory(
            db, ort="anderedokumente", create=True, category_path=category_path, year=str(year)
        )
    except ValueError:
        return
    file_name = str(document.new_filename or document.original_filename or src.name).strip() or src.name
    target = target_dir / file_name
    if target.resolve() == src.resolve():
        return
    if target.exists():
        stem, suffix = Path(file_name).stem, Path(file_name).suffix
        target = target_dir / f"{stem}_{str(document.content_hash or '')[:8] or 'copy'}{suffix}"
    try:
        shutil.move(str(src), str(target))
        document.file_path = str(target)
    except OSError as exc:
        logger.warning("other_local_place_failed document_id=%s reason=%s", str(document.id), str(exc)[:200])


def _try_sharepoint_copy_for_other_document(db: Session, document: DocumentOther) -> bool:
    """Async-style copy of an 'andere' document into the SharePoint share, under
    category subfolders + year, mirroring the invoice/order copy pattern."""
    path = Path(str(document.file_path or ""))
    if not path.exists():
        document.sharepoint_copy_status = "failed"
        document.sharepoint_copy_last_error = "local_file_missing"
        document.sharepoint_copy_last_attempt_at = datetime.now(UTC)
        document.sharepoint_copy_next_retry_at = datetime.now(UTC) + timedelta(minutes=15)
        document.sharepoint_copy_attempts = int(document.sharepoint_copy_attempts or 0) + 1
        return False
    root_url = get_sharepoint_url(db, ort="anderedokumente")
    if not root_url:
        return False
    file_name = str(document.new_filename or document.original_filename or path.name).strip() or path.name
    try:
        if str(document.sharepoint_copy_status or "") == "done" and str(document.sharepoint_item_id or "").strip():
            return True
        client = SharePointClient()
        root = client.resolve_shared_folder(root_url)
        if not root.drive_id or not root.id:
            raise SharePointError("anderedokumente root could not be resolved")
        parent_id = str(root.id)
        # Category subfolders (level by level) then year.
        for segment in [s for s in _other_document_category_path(db, document).split("/") if s]:
            folder = client.ensure_child_folder(root.drive_id, parent_id, segment)
            parent_id = str(folder.id)
        year_folder = client.ensure_child_folder(root.drive_id, parent_id, str(_other_document_year(document)))
        parent_id = str(year_folder.id)
        existing = client.find_child_by_name(root.drive_id, parent_id, file_name)
        if existing is not None and not existing.is_folder:
            document.sharepoint_item_id = existing.id
            document.sharepoint_copy_status = "done"
            document.sharepoint_copy_last_error = None
            document.sharepoint_copy_last_attempt_at = datetime.now(UTC)
            document.sharepoint_copy_next_retry_at = None
            document.sharepoint_copy_attempts = int(document.sharepoint_copy_attempts or 0) + 1
            return True
        uploaded = client.upload_file_to_folder(
            drive_id=root.drive_id,
            parent_item_id=parent_id,
            file_name=file_name,
            content=path.read_bytes(),
        )
        document.sharepoint_item_id = uploaded.id
        document.sharepoint_copy_status = "done"
        document.sharepoint_copy_last_error = None
        document.sharepoint_copy_last_attempt_at = datetime.now(UTC)
        document.sharepoint_copy_next_retry_at = None
        document.sharepoint_copy_attempts = int(document.sharepoint_copy_attempts or 0) + 1
        return True
    except Exception as exc:  # noqa: BLE001
        document.sharepoint_copy_status = "failed"
        document.sharepoint_copy_last_error = str(exc)[:600]
        document.sharepoint_copy_last_attempt_at = datetime.now(UTC)
        document.sharepoint_copy_next_retry_at = datetime.now(UTC) + timedelta(minutes=15)
        document.sharepoint_copy_attempts = int(document.sharepoint_copy_attempts or 0) + 1
        logger.warning("sharepoint other copy failed document_id=%s reason=%s", str(document.id), str(exc)[:240])
        return False


def _derive_other_modified_date(file_path: Path, item: MailStageItem) -> str | None:
    """Best-effort modification date for an 'andere' document: file mtime first
    (ingest fingerprint on disk), then the mail sent/received timestamp."""
    try:
        mtime = file_path.stat().st_mtime
        if mtime:
            return datetime.fromtimestamp(mtime, tz=UTC).isoformat()
    except (OSError, ValueError):
        pass
    for candidate in (item.sent_at, item.received_at):
        text = str(candidate or "").strip()
        if text:
            return text
    return None


def _sync_other_documents_from_stage_item(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
    doc_type_code: str,
) -> None:
    """Commit ``other`` (documents_other) attachments strictly via the modular
    commit engine (commit_for_doctype → commit_document_other). No legacy
    ``Document``/suscheine double-insert; the scheine path stays untouched.
    """
    owner_kind = _ENTITY_KIND_TO_OTHER_OWNER_KIND.get(str(item.entity_kind or "").strip(), OwnerKind.none.value)
    owner_id = (
        UUID(item.prematch_entity_id)
        if owner_kind != OwnerKind.none.value
        and item.prematch_entity_id
        and re.fullmatch(r"[0-9a-fA-F-]{36}", item.prematch_entity_id)
        else None
    )

    for att in attachments:
        features = dict(att.extracted_features or {})
        meta = dict(features.get("document_meta_manual") or {})
        notes = str(meta.get("notes") or "").strip() or None
        user_fields: dict[str, Any] = {
            "title": meta.get("title"),
            "summary": meta.get("summary"),
            "notes": notes,
            "category_id": meta.get("category_id"),
            "keywords": meta.get("keywords") if isinstance(meta.get("keywords"), list) else None,
            "document_modified_date": meta.get("document_modified_date"),
        }

        decision = evaluate_for_doctype(
            InputContext(
                doc_type_code="other",
                text_original=str(features.get("invoices_text_original") or att.ocr_text or ""),
                text_german=str(
                    features.get("invoice_text_german")
                    or features.get("translation_text_de")
                    or att.ocr_text
                    or ""
                ),
                attachment_filename=att.attachment_name,
                sender_email=item.sender_email,
                prematch_entity_kind=item.entity_kind,
                prematch_entity_id=str(item.prematch_entity_id) if item.prematch_entity_id else None,
                extracted_features=features,
            ),
            db=db,
        )

        commit_path = _copy_stage_attachment_for_commit(item, att, doc_type_code="other")
        file_path = commit_path or (Path(att.storage_path) if att.storage_path else None)
        if file_path is None or not file_path.exists():
            logger.warning(
                "skip_other_commit attachment=%s item=%s reason=missing_commit_file",
                att.id,
                item.id,
            )
            continue

        # Modification date: prefer file mtime (ingest fingerprint), then mail date.
        if not user_fields.get("document_modified_date"):
            user_fields["document_modified_date"] = _derive_other_modified_date(file_path, item)

        result = commit_for_doctype(
            db,
            doc_type_code="other",
            decision=decision,
            target=CommitTarget(
                scope="stage",
                owner_kind=owner_kind,
                owner_id=owner_id,
                file_path=str(file_path),
                original_filename=att.attachment_name,
                mime_type=_attachment_mime_type(att),
                size_bytes=att.size_bytes,
                content_hash=att.file_hash,
                ocr_text=att.ocr_text,
                source=DocumentSource.email.value,
                notes=notes,
                stage_item=item,
                stage_attachment=att,
                extra={"user_fields": user_fields},
            ),
            user_fields=user_fields,
        )

        if result.document_id:
            document = db.get(DocumentOther, result.document_id)
            if document is not None:
                _place_other_document_locally(db, document)
                _try_sharepoint_copy_for_other_document(db, document)


def _sync_non_invoice_documents_from_stage_item(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
) -> None:
    owner_kind = OwnerKind.contractor.value
    owner_id = UUID(item.prematch_entity_id) if item.prematch_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", item.prematch_entity_id) else None
    pending: list[MailStageAttachment] = []
    for att in attachments:
        att_effective = _effective_doc_type_code(_attachment_classification_code(att, item))
        if att_effective in INVOICE_CLASSIFICATIONS:
            continue
        if _attachment_is_scheine_type(att, item):
            _sync_scheine_attachment_from_stage_item(
                db,
                item=item,
                att=att,
                owner_kind=owner_kind,
                owner_id=owner_id,
            )
        else:
            pending.append(att)

    if not pending:
        return

    effective_code = _effective_doc_type_code(item.classification_type)
    if effective_code in INVOICE_CLASSIFICATIONS:
        return

    doc_type_code = CLASSIFICATION_TO_DOC_TYPE.get(item.classification_type) or effective_code
    if not doc_type_code:
        return
    doc_type_id = _resolve_document_type_id(db, doc_type_code)
    if not doc_type_id:
        return
    storage_table = _resolve_commit_storage_table(db, doc_type_code, item.entity_kind)
    from app.services.doc_type_registry import is_other_storage_table, is_suscheine_storage_table

    if not is_suscheine_storage_table(storage_table) and not is_other_storage_table(storage_table):
        return

    # documents_other is committed exclusively via the modular engine
    # (commit_document_other) — no legacy Document/suscheine double-insert.
    if is_other_storage_table(storage_table):
        _sync_other_documents_from_stage_item(
            db, item=item, attachments=pending, doc_type_code=doc_type_code
        )
        return

    owner_kind = (
        OwnerKind.supplier.value
        if item.entity_kind == "lieferant"
        else OwnerKind.contractor.value
    )
    owner_id = UUID(item.prematch_entity_id) if item.prematch_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", item.prematch_entity_id) else None

    for att in pending:
        features = dict(att.extracted_features or {})
        meta = _normalize_document_meta(features.get("document_meta_manual") or {})
        issue_date = _coerce_date(meta.get("issue_date"))
        valid_from = _coerce_date(meta.get("valid_from"))
        valid_until = _coerce_date(meta.get("valid_until"))
        if doc_type_code == "lift_platform_license":
            valid_until = None
        reference_no = str(meta.get("document_number") or "").strip() or None
        notes = str(meta.get("notes") or "").strip() or None

        existing_doc = db.execute(
            select(Document)
            .where(
                Document.content_hash == att.file_hash,
                Document.deleted_at.is_(None),
            )
            .order_by(Document.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if existing_doc is None:
            commit_path = _copy_stage_attachment_for_commit(item, att, doc_type_code=doc_type_code)
            file_path = commit_path or Path(att.storage_path)
            if not file_path.exists():
                continue
            existing_doc = Document(
                document_type_id=doc_type_id,
                file_path=str(file_path),
                original_filename=att.attachment_name,
                mime_type=_attachment_mime_type(att),
                size_bytes=att.size_bytes,
                source=DocumentSource.email.value,
                owner_kind=owner_kind,
                owner_id=owner_id,
                issue_date=issue_date,
                valid_from=valid_from,
                valid_until=valid_until,
                reference_no=reference_no,
                content_hash=att.file_hash,
                ocr_text=att.ocr_text,
                review_status=ReviewStatus.classified.value,
                status=DocumentStatus.assigned.value,
                notes=f"mail_stage_item={item.id}; {notes}" if notes else f"mail_stage_item={item.id}",
            )
            db.add(existing_doc)
            db.flush()
            _maybe_upload_contractor_scheine_to_sharepoint(
                db, document=existing_doc, owner_id=owner_id, document_type_id=doc_type_id,
            )
        else:
            existing_doc.document_type_id = doc_type_id
            existing_doc.owner_kind = owner_kind
            existing_doc.owner_id = owner_id
            commit_path = _copy_stage_attachment_for_commit(item, att, doc_type_code=doc_type_code)
            if commit_path is not None and commit_path.exists():
                existing_doc.file_path = str(commit_path)
            if att.attachment_name:
                existing_doc.original_filename = att.attachment_name
            if issue_date:
                existing_doc.issue_date = issue_date
            if valid_from:
                existing_doc.valid_from = valid_from
            if valid_until:
                existing_doc.valid_until = valid_until
            if reference_no:
                existing_doc.reference_no = reference_no
            if notes:
                existing_doc.notes = notes
            _maybe_upload_contractor_scheine_to_sharepoint(
                db, document=existing_doc, owner_id=owner_id, document_type_id=doc_type_id,
            )


def _sync_customer_documents_from_stage_item(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
) -> None:
    effective_code = _effective_doc_type_code(item.classification_type)
    if effective_code == "bank_statement":
        return
    doc_type_code = CLASSIFICATION_TO_DOC_TYPE.get(item.classification_type) or effective_code
    if not doc_type_code:
        return
    doc_type_id = _resolve_document_type_id(db, doc_type_code)
    if not doc_type_id:
        return
    storage_table = _resolve_commit_storage_table(db, doc_type_code, item.entity_kind)
    if storage_table != "documents_projects":
        return
    customer_id, customer_contact_id, mandant_id = _resolve_customer_document_parties(db, item=item)
    if not customer_id and not mandant_id:
        return

    for att in attachments:
        features = dict(att.extracted_features or {})
        meta = _normalize_document_meta(features.get("document_meta_manual") or {})
        issue_date = _coerce_date(meta.get("issue_date"))
        valid_from = _coerce_date(meta.get("valid_from"))
        valid_until = _coerce_date(meta.get("valid_until"))
        if doc_type_code == "lift_platform_license":
            valid_until = None
        reference_no = str(meta.get("document_number") or "").strip() or None
        notes = str(meta.get("notes") or "").strip() or None

        existing_doc = db.execute(
            select(DocumentProject)
            .where(
                DocumentProject.content_hash == att.file_hash,
                DocumentProject.deleted_at.is_(None),
            )
            .order_by(DocumentProject.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if existing_doc is None:
            file_path = Path(att.storage_path)
            if not file_path.exists():
                continue
            existing_doc = DocumentProject(
                document_type_id=doc_type_id,
                customer_id=customer_id,
                customer_contact_id=customer_contact_id,
                mandant_id=mandant_id,
                file_path=str(file_path),
                original_filename=att.attachment_name,
                mime_type=att.mime_type or "application/octet-stream",
                size_bytes=att.size_bytes,
                source=DocumentSource.email.value,
                valid_from=valid_from,
                valid_until=valid_until,
                reference_no=reference_no,
                content_hash=att.file_hash,
                ocr_text=att.ocr_text,
                translation_text_de=features.get("translation_text_de"),
                review_status=ReviewStatus.classified.value,
                status=DocumentStatus.assigned.value,
                source_stage_item_id=item.id,
                notes=f"mail_stage_item={item.id}; {notes}" if notes else f"mail_stage_item={item.id}",
            )
            db.add(existing_doc)
            db.flush()
        else:
            existing_doc.document_type_id = doc_type_id
            existing_doc.customer_id = customer_id or existing_doc.customer_id
            existing_doc.customer_contact_id = customer_contact_id or existing_doc.customer_contact_id
            existing_doc.mandant_id = mandant_id or existing_doc.mandant_id
            if valid_from:
                existing_doc.valid_from = valid_from
            if valid_until:
                existing_doc.valid_until = valid_until
            if reference_no:
                existing_doc.reference_no = reference_no
            if notes:
                existing_doc.notes = notes


def process_pending_attachment_enrichment(
    db: Session,
    *,
    mailbox: str | None = None,
    run_id: UUID | None = None,
    limit: int = 200,
    slow_limit: int | None = None,
) -> dict[str, Any]:
    remaining_filters = [
        MailStageAttachment.deleted_at.is_(None),
        MailStageAttachment.ocr_status.in_(["queued", "failed"]),
    ]
    if run_id is not None:
        remaining_filters.append(
            MailStageAttachment.mail_stage_item_id.in_(
                select(MailStageItem.id).where(
                    MailStageItem.run_id == run_id,
                    MailStageItem.deleted_at.is_(None),
                )
            )
        )
    elif mailbox:
        remaining_filters.append(
            MailStageAttachment.mail_stage_item_id.in_(
                select(MailStageItem.id).where(
                    MailStageItem.mailbox == mailbox,
                    MailStageItem.deleted_at.is_(None),
                )
            )
        )
    if not _ATTACHMENT_ANALYSIS_LOCK.acquire(blocking=False):
        remaining_locked = (
            db.execute(
                select(func.count(MailStageAttachment.id)).where(*remaining_filters)
            ).scalar_one()
            or 0
        )
        return {
            "processed": 0,
            "processed_fast": 0,
            "failed": 0,
            "remaining": int(remaining_locked),
            "deferred_vision": 0,
            "locked": True,
        }
    try:
        stmt = (
            select(MailStageAttachment, MailStageItem)
            .join(MailStageItem, MailStageAttachment.mail_stage_item_id == MailStageItem.id)
            .where(
                MailStageAttachment.deleted_at.is_(None),
                MailStageItem.deleted_at.is_(None),
                MailStageAttachment.ocr_status.in_(["queued", "failed"]),
            )
            .order_by(MailStageAttachment.created_at.asc())
            .limit(max(1, min(limit, 2000)))
        )
        if mailbox:
            stmt = stmt.where(MailStageItem.mailbox == mailbox)
        if run_id is not None:
            stmt = stmt.where(MailStageItem.run_id == run_id)

        rows = db.execute(stmt).all()
        processed = 0
        failed = 0
        deferred_vision = 0
        processed_fast = 0
        touched_items: dict[UUID, MailStageItem] = {}
        staged_text_cache: dict[str, tuple[str, str | None]] = {}
        fast_rows: list[tuple[MailStageAttachment, MailStageItem, str | None, str | None, str | None]] = []
        slow_rows: list[tuple[MailStageAttachment, MailStageItem]] = []

        for att, item in rows:
            preloaded_text: str | None = None
            preloaded_de: str | None = None
            preload_source: str | None = None
            cache_key = str(att.file_hash or "").strip()
            cached = staged_text_cache.get(cache_key)
            if cached:
                preloaded_text, preloaded_de = cached
                preload_source = "batch_hash_cache"
            else:
                cached_text, cached_de, cache_src = _load_cached_text_payload(db, item=item, att=att)
                if cached_text:
                    preloaded_text = cached_text
                    preloaded_de = cached_de
                    preload_source = cache_src
            if preloaded_text:
                fast_rows.append((att, item, preloaded_text, preloaded_de, preload_source))
                continue

            name_low = (att.attachment_name or "").lower()
            mime_low = (att.mime_type or "").lower()
            if name_low.endswith(".pdf") or "pdf" in mime_low:
                try:
                    p = Path(att.storage_path)
                    if p.exists():
                        quick_text = (extract_text_from_pdf_bytes(p.read_bytes()) or "").strip()
                        if quick_text:
                            fast_rows.append((att, item, quick_text[:100000], None, "pdf_textlayer_quick"))
                            continue
                except Exception:
                    pass
            slow_rows.append((att, item))

        for att, item, preloaded_text, preloaded_de, preload_source in fast_rows:
            try:
                _analyze_attachment(
                    db,
                    item=item,
                    att=att,
                    force=False,
                    preloaded_text=preloaded_text,
                    preloaded_translation_de=preloaded_de,
                    preload_source=preload_source,
                )
                after_text = str(att.ocr_text or "").strip()
                touched_items[item.id] = item
                key = str(att.file_hash or "").strip()
                if key and after_text:
                    after_features = dict(att.extracted_features or {})
                    after_de = str(
                        after_features.get("invoice_text_german")
                        or after_features.get("translation_text_de")
                        or ""
                    ).strip() or None
                    staged_text_cache[key] = (after_text[:100000], after_de[:100000] if after_de else None)
                processed += 1
                processed_fast += 1
            except Exception:
                att.ocr_status = "failed"
                touched_items[item.id] = item
                failed += 1
            db.commit()

        slow_budget = slow_limit if slow_limit is not None else max(3, min(25, max(1, int(limit // 40))))
        for att, item in slow_rows[:slow_budget]:
            try:
                _analyze_attachment(db, item=item, att=att, force=False)
                processed += 1
                touched_items[item.id] = item
            except Exception:
                att.ocr_status = "failed"
                touched_items[item.id] = item
                failed += 1
            db.commit()
        deferred_vision = max(0, len(slow_rows) - slow_budget)

        for touched in touched_items.values():
            if not touched.run_id:
                continue
            att_rows = list_stage_attachments(db, item_id=touched.id)
            counts = _attachment_ocr_counters(db, item_id=touched.id)
            stats = {
                "ready": counts.get("ready", 0),
                "queued": counts.get("queued", 0),
                "processing": counts.get("processing", 0),
                "failed": counts.get("failed", 0),
                "text_ready": sum(1 for a in att_rows if str(a.ocr_text or "").strip()),
                "pending_without_text": sum(
                    1
                    for a in att_rows
                    if str(a.ocr_status or "") in {"queued", "processing", "failed"}
                    and not str(a.ocr_text or "").strip()
                ),
            }
            live_state, live_reason = _mail_state_from_enrichment_stats(
                stats=stats,
                has_attachments=bool(touched.has_attachments),
            )
            _live_mail_upsert(
                run_id=touched.run_id,
                mailbox=touched.mailbox,
                message_id=touched.message_id,
                subject=touched.subject,
                sender=touched.sender_email or touched.sender_name,
                received_at=touched.received_at,
                mail_state=live_state,
                in_stage=True,
                stage_item_id=str(touched.id),
                stage_match_reason=live_reason,
            )

        remaining = (
            db.execute(
                select(func.count(MailStageAttachment.id)).where(*remaining_filters)
            ).scalar_one()
            or 0
        )
        return {
            "processed": processed,
            "processed_fast": processed_fast,
            "failed": failed,
            "remaining": int(remaining),
            "deferred_vision": int(deferred_vision),
            "locked": False,
        }
    finally:
        _ATTACHMENT_ANALYSIS_LOCK.release()


def repair_stale_attachment_flags(
    db: Session,
    *,
    mailbox: str | None = None,
    limit: int = 500,
) -> dict[str, Any]:
    """Clear ghost attachment flags where Graph itemAttachment refs inflated counts."""
    stmt = (
        select(MailStageItem)
        .where(
            MailStageItem.deleted_at.is_(None),
            or_(
                MailStageItem.has_attachments.is_(True),
                MailStageItem.attachment_count > 0,
            ),
        )
        .order_by(MailStageItem.updated_at.desc())
        .limit(max(1, min(limit, 5000)))
    )
    if mailbox:
        stmt = stmt.where(MailStageItem.mailbox == mailbox)
    rows = db.execute(stmt).scalars().all()
    checked = 0
    repaired = 0
    for item in rows:
        checked += 1
        before_count = int(item.attachment_count or 0)
        before_has = bool(item.has_attachments)
        _repair_stale_item_attachment_flags(db, item=item)
        if int(item.attachment_count or 0) != before_count or bool(item.has_attachments) != before_has:
            repaired += 1
    if repaired:
        db.commit()
    return {"checked": checked, "repaired": repaired}


def repair_stage_items_missing_attachments(
    db: Session,
    *,
    mailbox: str | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    stmt = (
        select(MailStageItem)
        .where(
            MailStageItem.deleted_at.is_(None),
            MailStageItem.attachment_count > 0,
        )
        .order_by(MailStageItem.created_at.desc())
        .limit(max(1, min(limit, 2000)))
    )
    if mailbox:
        stmt = stmt.where(MailStageItem.mailbox == mailbox)

    rows = db.execute(stmt).scalars().all()
    client = GraphMailClient()
    checked = 0
    repaired = 0
    failed_items = 0
    failed_attachment_downloads = 0
    failed_item_ids: list[str] = []
    for item in rows:
        checked += 1
        if _attachment_row_count(db, item_id=item.id) > 0:
            continue
        try:
            meta_rows = client.list_attachments(item.mailbox, item.message_id)
            stats = _ingest_stage_item_attachments(
                db,
                client=client,
                item=item,
                attachment_meta=meta_rows,
            )
            _apply_graph_attachment_truth_on_item(
                db,
                item,
                graph_has_attachments=bool(meta_rows),
                attachment_meta=meta_rows,
            )
            failed_attachment_downloads += int(stats["failed"])
            if int(stats["stored"]) > 0:
                repaired += 1
            db.commit()
        except Exception as exc:  # noqa: BLE001
            failed_items += 1
            failed_item_ids.append(str(item.id))
            logger.warning(
                "mail-stage attachment repair failed item_id=%s mailbox=%s message_id=%s reason=%s",
                str(item.id),
                item.mailbox,
                item.message_id,
                str(exc)[:240],
            )
            db.rollback()
    return {
        "checked": checked,
        "repaired": repaired,
        "failed_items": failed_items,
        "failed_attachment_downloads": failed_attachment_downloads,
        "failed_item_ids": failed_item_ids,
    }


def _research_hits_from_records(
    token_blob: str,
    records: list[dict[str, Any]],
    *,
    sender_email: str | None = None,
    counterparty_emails: list[str] | None = None,
) -> list[dict[str, Any]]:
    _ = (sender_email, counterparty_emails)
    from app.services.matchers.identity_fallback import score_research_token_hits

    return score_research_token_hits(token_blob=token_blob, records=records)


def _merge_research_hits(*groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for group in groups:
        for hit in group:
            entity_id = str(hit.get("entity_id") or "").strip()
            if not entity_id or entity_id in seen:
                continue
            seen.add(entity_id)
            merged.append(hit)
    merged.sort(key=lambda row: -float(row.get("confidence") or 0.0))
    return merged


def _identity_research_hits(
    identity_hits: list[dict[str, Any]],
    *,
    kind: str,
    parent_kind: str | None = None,
    label_lookup: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    labels = label_lookup or {}
    for row in identity_hits:
        entity_id = str(row.get("entity_id") or "").strip()
        label = str(row.get("label") or entity_id)
        if str(row.get("kind") or "") == kind and entity_id:
            out.append(
                {
                    "entity_id": entity_id,
                    "label": label,
                    "confidence": float(row.get("score") or 0.0),
                    "reason": f"identity_{row.get('source') or 'match'}",
                }
            )
            continue
        if not parent_kind or str(row.get("parent_entity_kind") or "") != parent_kind:
            continue
        parent_id = str(row.get("parent_entity_id") or "").strip()
        if not parent_id:
            continue
        out.append(
            {
                "entity_id": parent_id,
                "label": labels.get(parent_id) or label,
                "confidence": float(row.get("score") or 0.0),
                "reason": f"identity_parent_{row.get('source') or 'match'}",
            }
        )
    return out


def _score_hits(
    token_blob: str,
    candidates: list[tuple[str, str, str]],
    *,
    sender_email: str | None = None,
    counterparty_emails: list[str] | None = None,
) -> list[dict[str, Any]]:
    from app.services.matchers.identity_fallback import score_research_token_hits

    records = [
        {
            "kind": "unknown",
            "entity_id": entity_id,
            "label": label,
            "keys": [k for k in str(key_blob or "").split(" ") if k],
        }
        for entity_id, label, key_blob in candidates
    ]
    return score_research_token_hits(token_blob=token_blob, records=records)[:8]


def build_stage_item_research(db: Session, *, item_id: UUID) -> dict[str, Any]:
    item = db.get(MailStageItem, item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")

    attachments = list_stage_attachments(db, item.id)
    match_ctx = _resolve_matching_context(item, mailbox=item.mailbox)
    recipient_hints = list(match_ctx.get("recipient_addresses") or [])
    counterparty_emails = list(match_ctx.get("counterparty_emails") or [])
    research_identity_email = counterparty_emails[0] if counterparty_emails else item.sender_email
    token_blob = _build_matching_token_blob(
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=stage_item_mail_body_text(item),
        signature_text=item.signature_text,
        attachment_names=[str(att.attachment_name or "") for att in attachments],
        recipient_hints=recipient_hints,
        attachment_texts=[str(att.ocr_text or "") for att in attachments],
    )

    contractor_candidates = [
        (
            str(c.id),
            f"{c.contractor_name} {c.contractor_first_name or ''}".strip(),
            " ".join([_normalize(c.contractor_name), _normalize(c.contractor_first_name), _normalize(c.contractor_email)]),
        )
        for c in db.execute(select(Contractor).where(Contractor.deleted_at.is_(None))).scalars().all()
    ]
    customer_rows = list(db.execute(select(Customer).where(Customer.deleted_at.is_(None))).scalars().all())
    customer_by_id = {str(c.id): c for c in customer_rows}
    customer_records = [
        {
            "kind": "kunde",
            "entity_id": str(c.id),
            "label": c.company_name,
            "keys": [c.company_name, c.company_name_normalized],
            "exact_emails": [],
            "domains": _collect_entity_domains(email_domain=getattr(c, "customer_domain", None), emails=[]),
            "require_domain_for_token": True,
            "reason_domain": "research_domain_kunde",
            "reason_token": "research_token_kunde",
            "token_base_score": 0.56,
            "domain_base_score": 0.72,
            "sort_rank": 30,
        }
        for c in customer_rows
    ]
    contact_candidates = [
        (
            str(cc.id),
            f"{cc.last_name}, {cc.first_name or ''}".strip(", "),
            " ".join([_normalize(cc.first_name), _normalize(cc.last_name), _normalize(cc.email), _normalize(cc.position)]),
        )
        for cc in db.execute(select(CustomerContact).where(CustomerContact.deleted_at.is_(None))).scalars().all()
    ]
    mandant_candidates = [
        (
            str(m.id),
            m.company_name,
            " ".join([_normalize(m.company_name), _normalize(m.company_name_normalized)]),
        )
        for m in db.execute(select(Mandant).where(Mandant.deleted_at.is_(None))).scalars().all()
    ]
    mandant_contact_candidates = [
        (
            str(mc.id),
            f"{mc.last_name}, {mc.first_name or ''}".strip(", "),
            " ".join([_normalize(mc.first_name), _normalize(mc.last_name), _normalize(mc.email), _normalize(mc.position)]),
        )
        for mc in db.execute(select(MandantContact).where(MandantContact.deleted_at.is_(None))).scalars().all()
    ]
    supplier_candidates = [
        (
            str(s.id),
            s.name,
            " ".join([_normalize(s.name), _normalize(s.name_normalized), _normalize(s.email)]),
        )
        for s in db.execute(select(Supplier).where(Supplier.deleted_at.is_(None))).scalars().all()
    ]

    hash_hits: list[dict[str, Any]] = []
    hash_to_doc_id = _resolve_document_ids_by_hash(
        db,
        [str(att.file_hash or "") for att in attachments],
    )
    for att in attachments:
        doc_id = hash_to_doc_id.get(str(att.file_hash or "").strip())
        doc_id_str = str(doc_id) if doc_id else None
        if att.existing_document_id != doc_id_str:
            att.existing_document_id = doc_id_str
        if doc_id and not att.is_duplicate:
            att.is_duplicate = True
        hash_hits.append(
            {
                "attachment_id": str(att.id),
                "attachment_name": att.attachment_name,
                "file_hash": att.file_hash,
                "existing_document_id": doc_id_str or att.existing_document_id,
                "confidence": 0.99 if doc_id else 0.0,
                "reason": "exact_file_hash_match" if doc_id else "no_hash_match",
            }
        )

    takeover_suggestion = _build_takeover_suggestion(db, item, attachments)
    identity_hits = _resolve_identity_candidates(
        db,
        sender_email=research_identity_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=stage_item_mail_body_text(item),
        signature_text=item.signature_text,
        attachment_names=[str(att.attachment_name or "") for att in attachments],
        recipient_hints=recipient_hints,
        mailbox=item.mailbox,
        direction=match_ctx.get("direction"),
        has_attachments=bool(attachments),
    )
    customer_label_lookup = {str(c.id): str(c.company_name or c.id) for c in customer_rows}
    kunde_hits = _merge_research_hits(
        _research_hits_from_records(
            token_blob,
            customer_records,
            sender_email=research_identity_email,
            counterparty_emails=counterparty_emails,
        ),
        _identity_research_hits(
            identity_hits,
            kind="kunde",
            parent_kind="kunde",
            label_lookup=customer_label_lookup,
        ),
    )
    invoice_candidate = {
        "invoice_nr": takeover_suggestion.get("invoice_nr"),
        "value_gross_euro": takeover_suggestion.get("value_gross_euro"),
        "value_net_euro": takeover_suggestion.get("value_net_euro"),
        "value_vat_euro": takeover_suggestion.get("value_vat_euro"),
        "value_gross_euro": takeover_suggestion.get("value_gross_euro"),
        "tax_exchange": takeover_suggestion.get("tax_exchange"),
        "sender_email": takeover_suggestion.get("sender_email"),
        "sender_company": takeover_suggestion.get("sender_company"),
    }

    return {
        "item_id": str(item.id),
        "best": {
            "subunternehmer": _score_hits(token_blob, contractor_candidates, sender_email=research_identity_email, counterparty_emails=counterparty_emails)[:3],
            "kunde": kunde_hits[:3],
            "kundenkontakt": _score_hits(token_blob, contact_candidates, sender_email=research_identity_email, counterparty_emails=counterparty_emails)[:3],
            "mandant": _score_hits(token_blob, mandant_candidates, sender_email=research_identity_email, counterparty_emails=counterparty_emails)[:3],
            "mandantkontakt": _score_hits(token_blob, mandant_contact_candidates, sender_email=research_identity_email, counterparty_emails=counterparty_emails)[:3],
            "lieferant": _score_hits(token_blob, supplier_candidates, sender_email=research_identity_email, counterparty_emails=counterparty_emails)[:3],
            "documents_by_hash": [h for h in hash_hits if h["existing_document_id"]],
        },
        "alternatives": {
            "subunternehmer": _score_hits(token_blob, contractor_candidates, sender_email=research_identity_email, counterparty_emails=counterparty_emails)[3:8],
            "kunde": kunde_hits[3:8],
            "kundenkontakt": _score_hits(token_blob, contact_candidates, sender_email=research_identity_email, counterparty_emails=counterparty_emails)[3:8],
            "mandant": _score_hits(token_blob, mandant_candidates, sender_email=research_identity_email, counterparty_emails=counterparty_emails)[3:8],
            "mandantkontakt": _score_hits(token_blob, mandant_contact_candidates, sender_email=research_identity_email, counterparty_emails=counterparty_emails)[3:8],
            "lieferant": _score_hits(token_blob, supplier_candidates, sender_email=research_identity_email, counterparty_emails=counterparty_emails)[3:8],
            "documents_by_hash": [h for h in hash_hits if not h["existing_document_id"]],
        },
        "takeover_suggestion": takeover_suggestion,
        "invoice_candidate": invoice_candidate,
    }


def _normalize_company_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _normalize(value)).strip("_")


def _parse_optional_date(value: Any) -> date | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _create_action_event(
    db: Session,
    *,
    item_id: UUID,
    action_type: str,
    status: str,
    message: str,
    payload: dict[str, Any] | None,
) -> MailStageActionEvent:
    event = MailStageActionEvent(
        mail_stage_item_id=item_id,
        action_type=action_type,
        result_status=status,
        message=message[:2000],
        payload=payload or {},
    )
    db.add(event)
    return event


def list_stage_action_events(db: Session, *, item_id: UUID) -> list[MailStageActionEvent]:
    return db.execute(
        select(MailStageActionEvent)
        .where(MailStageActionEvent.mail_stage_item_id == item_id)
        .order_by(MailStageActionEvent.created_at.desc())
    ).scalars().all()


def _counterparty_email_for_stage_item(item: MailStageItem) -> str | None:
    """Primary probe email (sent→recipient, received→sender) for contact create/link."""
    from app.services.matchers.email_bool import resolve_matching_context

    reasons = dict(item.matching_reasons or {})
    counterparty = [str(e or "").strip().lower() for e in (reasons.get("counterparty_emails") or []) if str(e or "").strip()]
    if counterparty:
        return counterparty[0]
    ctx = resolve_matching_context(item=item, mailbox=item.mailbox)
    probe = [str(e or "").strip().lower() for e in (ctx.get("counterparty_emails") or []) if str(e or "").strip()]
    return probe[0] if probe else None


def _contact_label_from_names(first_name: str | None, last_name: str | None) -> str | None:
    label = f"{last_name or ''}, {first_name or ''}".strip(", ")
    return label or None


def _link_created_contact_to_stage_item(
    db: Session,
    item: MailStageItem,
    *,
    contact_id: str,
    contact_label: str | None,
    contact_kind: str,
) -> None:
    reasons = dict(item.matching_reasons or {})
    reasons["prematch_contact_id"] = contact_id
    reasons["prematch_contact_label"] = contact_label
    reasons["prematch_contact_inherited_from_entity"] = False
    reasons["identity_selected_kind"] = contact_kind
    if contact_kind == "mandantkontakt":
        reasons["mandant_contact_id"] = contact_id
    item.matching_reasons = reasons
    from app.services.matchers.email_bool import (
        build_mail_matching_preview,
        reapply_missing_prematch_contact_if_exact_email,
    )

    attachments = list_stage_attachments(db, item.id)
    reapply_missing_prematch_contact_if_exact_email(
        db,
        item,
        attachment_names=[str(a.attachment_name or "") for a in attachments if str(a.attachment_name or "").strip()],
    )
    _reconcile_matching_blockers_with_contact(db, item)
    item.mail_matching_preview = build_mail_matching_preview(db, item=item)


def apply_stage_item_action(
    db: Session,
    *,
    item_id: UUID,
    action_type: str,
    payload: dict[str, Any] | None,
    auto_commit: bool = True,
) -> tuple[MailStageItem, MailStageActionEvent]:
    if action_type not in ACTION_TYPES:
        raise ValueError("Unsupported action_type")
    item = db.get(MailStageItem, item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")
    data = payload or {}
    message = "ok"

    if action_type == "link_entity":
        entity_id = str(data.get("entity_id") or "").strip()
        entity_kind = str(data.get("entity_kind") or item.entity_kind).strip()
        if not entity_id:
            raise ValueError("entity_id required for link_entity")
        item.entity_kind = entity_kind or item.entity_kind
        item.prematch_entity_id = entity_id
        item.prematch_label = str(data.get("label") or item.prematch_label or entity_id)[:255]
        item.matching_status = "matched"
        message = "entity linked"

    elif action_type == "create_subunternehmer":
        last_name = str(data.get("contractor_name") or "").strip()
        if not last_name:
            raise ValueError("contractor_name required")
        first_name = str(data.get("contractor_first_name") or "").strip() or None
        contractor = Contractor(
            contractor_name=last_name[:255],
            contractor_first_name=first_name[:255] if first_name else None,
            contractor_name_normalized=_normalize_company_name(f"{last_name}_{first_name or ''}")[:255],
            contractor_company=str(data.get("contractor_company") or data.get("sendercompany") or "").strip()[:255] or None,
            contractor_email=str(data.get("contractor_email") or data.get("senderemail") or item.sender_email or "").strip().lower() or None,
            contractor_email_alt_1=str(data.get("contractor_email_alt_1") or "").strip().lower() or None,
            contractor_email_alt_2=str(data.get("contractor_email_alt_2") or "").strip().lower() or None,
            contractor_phone=str(data.get("contractor_phone") or "").strip() or None,
            contractor_street=str(data.get("contractor_street") or data.get("senderstreet") or "").strip() or None,
            contractor_house_number=str(data.get("contractor_house_number") or data.get("senderhausnr") or "").strip() or None,
            contractor_postal_code=str(data.get("contractor_postal_code") or data.get("senderplz") or "").strip() or None,
            contractor_city=str(data.get("contractor_city") or data.get("sendercity") or "").strip() or None,
            contractor_country=str(data.get("contractor_country") or data.get("sendercountry") or "Deutschland").strip() or "Deutschland",
            contractor_sstart=_parse_optional_date(data.get("contractor_sstart")),
            contractor_contract_nr_germany=str(data.get("contractor_contract_nr_germany") or "").strip()[:64] or None,
            contractor_contract_nr_poland=str(data.get("contractor_contract_nr_poland") or "").strip()[:64] or None,
            contractor_tax_id_pl_nip=str(data.get("contractor_tax_id_pl_nip") or "").strip()[:32] or None,
            contractor_notes=str(data.get("contractor_notes") or "").strip() or None,
            contractor_active=bool(data.get("contractor_active", True)),
        )
        db.add(contractor)
        db.flush()
        try:
            ensure_contractor_sharepoint_folder(contractor)
        except Exception as exc:  # noqa: BLE001
            logger.warning("sharepoint folder create failed contractor_id=%s: %s", contractor.id, exc)
        item.entity_kind = "subunternehmer"
        item.prematch_entity_id = str(contractor.id)
        item.prematch_label = f"{contractor.contractor_name} {contractor.contractor_first_name or ''}".strip()
        item.matching_status = "matched"
        message = "subunternehmer created and linked"

    elif action_type == "create_kunde":
        company_name = str(data.get("company_name") or "").strip()
        if not company_name:
            raise ValueError("company_name required")
        customer = Customer(
            company_name=company_name[:255],
            company_name_normalized=_normalize_company_name(company_name)[:255],
            street=str(data.get("street") or data.get("senderstreet") or "").strip() or None,
            house_number=str(data.get("house_number") or data.get("senderhausnr") or "").strip() or None,
            postal_code=str(data.get("postal_code") or data.get("senderplz") or "").strip() or None,
            city=str(data.get("city") or data.get("sendercity") or "").strip() or None,
            country=str(data.get("country") or data.get("sendercountry") or "Deutschland").strip() or "Deutschland",
            customer_email=str(data.get("customer_email") or data.get("senderemail") or item.sender_email or "").strip().lower() or None,
            customer_phone=str(data.get("customer_phone") or "").strip() or None,
            customer_domain=str(data.get("customer_domain") or "").strip().lower() or None,
            status=str(data.get("status") or "active").strip() or "active",
            notes=str(data.get("notes") or "").strip() or None,
        )
        db.add(customer)
        db.flush()
        item.entity_kind = "kunde"
        item.prematch_entity_id = str(customer.id)
        item.prematch_label = customer.company_name
        item.matching_status = "matched"
        message = "kunde created and linked"
        from app.services.entity_crm_enrichment_jobs import schedule_customer_crm_enrichment

        schedule_customer_crm_enrichment(customer.id)

    elif action_type == "create_mandant":
        company_name = str(data.get("company_name") or data.get("name") or "").strip()
        if not company_name:
            raise ValueError("company_name required")
        mandant = Mandant(
            company_name=company_name[:255],
            company_name_normalized=_normalize_company_name(company_name)[:255],
            street=str(data.get("street") or data.get("sender_street") or data.get("senderstreet") or "").strip() or None,
            house_number=str(data.get("house_number") or data.get("sender_hausnr") or data.get("senderhausnr") or "").strip() or None,
            postal_code=str(data.get("postal_code") or data.get("sender_plz") or data.get("senderplz") or "").strip() or None,
            city=str(data.get("city") or data.get("sender_city") or data.get("sendercity") or "").strip() or None,
            country=str(data.get("country") or data.get("sender_country") or data.get("sendercountry") or "Deutschland").strip() or "Deutschland",
            email_domain=str(data.get("email_domain") or "").strip().lower() or None,
            status=str(data.get("status") or "active").strip() or "active",
            notes=str(data.get("notes") or "created_from_mail_stage_mandant").strip() or "created_from_mail_stage_mandant",
        )
        db.add(mandant)
        db.flush()
        item.entity_kind = "mandant"
        item.prematch_entity_id = str(mandant.id)
        item.prematch_label = mandant.company_name
        item.matching_status = "matched"
        message = "mandant created and linked"

    elif action_type == "create_lieferant":
        supplier_name = str(data.get("name") or "").strip()
        if not supplier_name:
            raise ValueError("name required")
        first_name = str(data.get("first_name") or data.get("senderfirstname") or data.get("sender_firstname") or "").strip() or None
        street = str(data.get("street") or data.get("senderstreet") or data.get("sender_street") or "").strip() or None
        house_number = str(data.get("house_number") or data.get("senderhausnr") or data.get("sender_hausnr") or "").strip() or None
        postal_code = str(data.get("postal_code") or data.get("senderplz") or data.get("sender_plz") or "").strip() or None
        city = str(data.get("city") or data.get("sendercity") or data.get("sender_city") or "").strip() or None
        country = str(data.get("country") or data.get("sendercountry") or data.get("sender_country") or "Deutschland").strip() or "Deutschland"
        phone = str(data.get("phone") or data.get("senderphone") or "").strip() or None
        tax_id = str(data.get("tax_id") or "").strip() or None
        supplier = Supplier(
            name=supplier_name[:255],
            name_normalized=_normalize_company_name(supplier_name)[:255],
            company=str(data.get("company") or data.get("sendercompany") or "").strip()[:255] or None,
            first_name=first_name[:255] if first_name else None,
            category=str(data.get("category") or "").strip()[:128] or None,
            email=str(data.get("email") or data.get("senderemail") or item.sender_email or "").strip().lower() or None,
            email_domain=str(data.get("email_domain") or "").strip().lower() or None,
            phone=phone[:64] if phone else None,
            mobile_phone=str(data.get("mobile_phone") or "").strip()[:64] or None,
            fax_number=str(data.get("fax_number") or "").strip()[:64] or None,
            street=street,
            house_number=house_number[:32] if house_number else None,
            postal_code=postal_code[:32] if postal_code else None,
            city=city[:128] if city else None,
            country=country[:128] if country else None,
            tax_id=tax_id[:64] if tax_id else None,
            kundennummer=str(data.get("kundennummer") or "").strip()[:64] or None,
            status=str(data.get("status") or "active").strip() or "active",
            notes=str(data.get("notes") or "").strip() or None,
        )
        db.add(supplier)
        db.flush()
        item.entity_kind = "lieferant"
        item.prematch_entity_id = str(supplier.id)
        item.prematch_label = supplier.name
        item.matching_status = "matched"
        message = "lieferant created and linked"

    elif action_type == "create_kundenkontakt":
        customer_id = str(data.get("customer_id") or item.prematch_entity_id or "").strip()
        last_name = str(data.get("last_name") or "").strip()
        if not customer_id or not last_name:
            raise ValueError("customer_id and last_name required")
        customer = db.get(Customer, UUID(customer_id))
        if not customer or customer.deleted_at is not None:
            raise ValueError("customer_id invalid")
        contact = CustomerContact(
            customer_id=UUID(customer_id),
            first_name=str(data.get("first_name") or "").strip() or None,
            last_name=last_name[:255],
            email=str(data.get("email") or "").strip().lower()
            or _counterparty_email_for_stage_item(item)
            or str(item.sender_email or "").strip().lower()
            or None,
            phone=str(data.get("phone") or "").strip() or None,
            position=str(data.get("position") or "").strip() or None,
            notes=str(data.get("notes") or "").strip() or None,
            active=bool(data.get("active", True)),
        )
        db.add(contact)
        db.flush()
        item.entity_kind = "kunde"
        item.prematch_entity_id = str(customer.id)
        item.prematch_label = customer.company_name
        item.matching_status = "matched"
        _link_created_contact_to_stage_item(
            db,
            item,
            contact_id=str(contact.id),
            contact_label=_contact_label_from_names(contact.first_name, contact.last_name),
            contact_kind="kundenkontakt",
        )
        message = "kundenkontakt created and customer linked"
        from app.services.entity_crm_enrichment_jobs import schedule_customer_contact_crm_enrichment

        schedule_customer_contact_crm_enrichment(contact.id)

    elif action_type == "create_subunternehmerkontakt":
        contractor_id = str(data.get("contractor_id") or item.prematch_entity_id or "").strip()
        last_name = str(data.get("last_name") or "").strip()
        if not contractor_id or not last_name:
            raise ValueError("contractor_id and last_name required")
        contractor = db.get(Contractor, UUID(contractor_id))
        if not contractor or contractor.deleted_at is not None:
            raise ValueError("contractor_id invalid")
        contact = ContractorContact(
            contractor_id=UUID(contractor_id),
            first_name=str(data.get("first_name") or "").strip() or None,
            last_name=last_name[:255],
            email=str(data.get("email") or "").strip().lower()
            or _counterparty_email_for_stage_item(item)
            or str(item.sender_email or "").strip().lower()
            or None,
            phone=str(data.get("phone") or "").strip() or None,
            position=str(data.get("position") or "").strip() or None,
            notes=str(data.get("notes") or "").strip() or None,
            active=bool(data.get("active", True)),
        )
        db.add(contact)
        db.flush()
        item.entity_kind = "subunternehmer"
        item.prematch_entity_id = str(contractor.id)
        item.prematch_label = f"{contractor.contractor_name} {contractor.contractor_first_name or ''}".strip()
        item.matching_status = "matched"
        _link_created_contact_to_stage_item(
            db,
            item,
            contact_id=str(contact.id),
            contact_label=_contact_label_from_names(contact.first_name, contact.last_name),
            contact_kind="subunternehmerkontakt",
        )
        message = "subunternehmerkontakt created and contractor linked"

    elif action_type == "create_lieferantenkontakt":
        supplier_id = str(data.get("supplier_id") or item.prematch_entity_id or "").strip()
        last_name = str(data.get("last_name") or "").strip()
        if not supplier_id or not last_name:
            raise ValueError("supplier_id and last_name required")
        supplier = db.get(Supplier, UUID(supplier_id))
        if not supplier or supplier.deleted_at is not None:
            raise ValueError("supplier_id invalid")
        contact = SupplierContact(
            supplier_id=UUID(supplier_id),
            first_name=str(data.get("first_name") or "").strip() or None,
            last_name=last_name[:255],
            email=str(data.get("email") or "").strip().lower()
            or _counterparty_email_for_stage_item(item)
            or str(item.sender_email or "").strip().lower()
            or None,
            phone=str(data.get("phone") or "").strip() or None,
            position=str(data.get("position") or "").strip() or None,
            notes=str(data.get("notes") or "").strip() or None,
            active=bool(data.get("active", True)),
        )
        db.add(contact)
        db.flush()
        item.entity_kind = "lieferant"
        item.prematch_entity_id = str(supplier.id)
        item.prematch_label = supplier.name
        item.matching_status = "matched"
        _link_created_contact_to_stage_item(
            db,
            item,
            contact_id=str(contact.id),
            contact_label=_contact_label_from_names(contact.first_name, contact.last_name),
            contact_kind="lieferantenkontakt",
        )
        message = "lieferantenkontakt created and supplier linked"

    elif action_type == "create_eingangsrechnung":
        contractor_id = data.get("contractor_id") or item.prematch_entity_id
        inv = SubcontractorInvoiceEntry(
            contractor_id=UUID(str(contractor_id)) if contractor_id else None,
            invoice_no=str(data.get("invoice_no") or "").strip() or None,
            currency=str(data.get("currency") or "EUR")[:3],
            line_amount=float(data.get("line_amount")) if data.get("line_amount") is not None else None,
            source_document_id=UUID(str(data.get("source_document_id"))) if data.get("source_document_id") else None,
        )
        db.add(inv)
        item.classification_type = "subcontractor_invoice"
        item.matching_status = "matched" if contractor_id else item.matching_status
        message = "eingangsrechnung entry created"

    elif action_type == "mark_mahnung":
        item.classification_type = "mahnung"
        item.matching_status = "needs_review"
        message = "mahnung workflow status marked"

    elif action_type == "mark_schein_processed":
        item.classification_type = "other_proof"
        item.matching_status = "matched" if item.prematch_entity_id else "needs_review"
        message = "schein processed marker updated"

    elif action_type == "upsert_document_metadata":
        attachment_id_raw = str(data.get("attachment_id") or "").strip()
        if not re.fullmatch(r"[0-9a-fA-F-]{36}", attachment_id_raw):
            raise ValueError("attachment_id required")
        attachment = db.get(MailStageAttachment, UUID(attachment_id_raw))
        if not attachment or attachment.deleted_at is not None or attachment.mail_stage_item_id != item.id:
            raise ValueError("attachment not found for item")
        features = dict(attachment.extracted_features or {})
        # Resolve the doc-type so _patch_document_meta selects the right field registry.
        meta_code_for_patch = str(
            data.get("document_type_code") or data.get("classification_type") or ""
        ).strip()
        if not meta_code_for_patch:
            meta_code_for_patch = _attachment_classification_code(attachment, item) or ""
        patched_meta = _patch_document_meta(
            features.get("document_meta_manual"),
            data,
            meta_code_for_patch,
        )
        features["document_meta_manual"] = patched_meta
        attachment.extracted_features = features
        meta_code = str(data.get("document_type_code") or data.get("classification_type") or "").strip()
        if meta_code:  # only update classification when explicitly provided in the save payload
            attachment.extracted_classification = meta_code
            features["classification_hint"] = meta_code
            attachment.extracted_features = features
        elif not attachment.extracted_classification:
            att_code = _attachment_classification_code(attachment, item)
            if att_code:
                attachment.extracted_classification = att_code
        _recompute_item_classification_aggregate(db, item)
        item.matching_status = "matched" if item.prematch_entity_id else item.matching_status
        message = "document metadata updated"

    event = _create_action_event(
        db,
        item_id=item.id,
        action_type=action_type,
        status="ok",
        message=message,
        payload=data,
    )
    if auto_commit:
        db.commit()
        db.refresh(item)
        db.refresh(event)
    else:
        db.flush()
    return item, event


def _validate_confirmable(
    db: Session,
    item: MailStageItem,
) -> None:
    if item.processing_state != "staged":
        raise ValueError("item_not_staged")
    kind = str(item.entity_kind or "unknown").strip() or "unknown"
    if kind == "unknown":
        return
    _assert_classification_allowed_for_entity(
        db,
        code=item.classification_type,
        entity_kind=item.entity_kind,
    )


def _resolve_commit_entity_if_needed(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
) -> None:
    kind = str(item.entity_kind or "unknown").strip() or "unknown"
    if _has_manual_override(item) and kind != "unknown" and item.prematch_entity_id:
        from app.services.matchers.email_bool import sync_mail_classification_from_entity

        sync_mail_classification_from_entity(item, db=db, force=True)
        if attachments:
            _recompute_item_classification_aggregate(db, item)
        db.flush()
        return
    attachment_names = [str(att.attachment_name or "") for att in attachments if str(att.attachment_name or "").strip()]
    attachment_classifications = [
        str(att.extracted_classification or "").strip()
        for att in attachments
        if str(att.extracted_classification or "").strip()
    ]
    from app.services.matchers.email_bool import (
        reapply_empty_identity_if_exact_email,
        resolve_staged_item_identity_for_commit,
    )

    reapply_empty_identity_if_exact_email(
        db,
        item,
        attachment_names=attachment_names,
        attachment_texts=[str(att.ocr_text or "") for att in attachments],
        attachment_classifications=attachment_classifications,
    )
    if resolve_staged_item_identity_for_commit(
        db,
        item,
        attachment_names=attachment_names,
        attachment_texts=[str(att.ocr_text or "") for att in attachments],
        attachment_classifications=attachment_classifications,
    ):
        db.flush()
        if attachments:
            _recompute_item_classification_aggregate(db, item)
            db.flush()


def _stage_raw_root() -> Path:
    return resolve_storage_directory(None, ort="raw_email", create=False)


def _collect_stage_attachment_paths(db: Session, *, item_id: UUID) -> list[Path]:
    paths = db.execute(
        select(MailStageAttachment.storage_path).where(MailStageAttachment.mail_stage_item_id == item_id)
    ).scalars().all()
    return [Path(str(path)) for path in paths if path]


def _cleanup_stage_files(paths: list[Path]) -> None:
    root = _stage_raw_root().resolve()
    cleaned_dirs: set[Path] = set()
    for path in paths:
        try:
            resolved = Path(path).resolve()
            if root not in resolved.parents and resolved != root:
                continue
            if resolved.is_file():
                resolved.unlink(missing_ok=True)
                cleaned_dirs.add(resolved.parent)
        except Exception:
            continue
    for directory in sorted(cleaned_dirs, key=lambda p: len(p.parts), reverse=True):
        try:
            if directory.is_dir() and not any(directory.iterdir()):
                directory.rmdir()
        except Exception:
            continue


def _hard_delete_stage_runtime_data(db: Session, *, item_id: UUID) -> None:
    """Löscht alle Stage-Laufzeitdaten nach erfolgreichem Commit.

    Explizite Reihenfolge (Attachments vor Item) verhindert den PostgreSQL-Deadlock,
    der durch nicht-deterministisches CASCADE bei gleichzeitigen Commits entstand.
    Retry-Wrapper fängt verbleibende DeadlockDetected-Ausnahmen ab (max. 3 Versuche).
    """
    import time

    for attempt in range(3):
        try:
            # 1. Attachments explizit löschen — vor dem Stage-Item, um CASCADE-Deadlock zu vermeiden
            db.execute(
                delete(MailStageAttachment).where(
                    MailStageAttachment.mail_stage_item_id == item_id
                )
            )
            # 2. Storage-Verknüpfungen
            storage_ids = db.execute(
                select(MailStorage.id).where(MailStorage.source_stage_item_id == item_id)
            ).scalars().all()
            if storage_ids:
                db.execute(
                    delete(MailStorageAttachment).where(
                        MailStorageAttachment.mail_storage_id.in_(storage_ids)
                    )
                )
                db.execute(
                    delete(MailStorage).where(MailStorage.id.in_(storage_ids))
                )
            # 3. Stage-Item zuletzt
            db.execute(delete(MailStageItem).where(MailStageItem.id == item_id))
            return
        except Exception as exc:
            # Nur bei Deadlock retry — alle anderen Fehler sofort weiterwerfen
            from psycopg.errors import DeadlockDetected  # type: ignore[import]

            if not isinstance(exc.__cause__, DeadlockDetected) and "deadlock" not in str(exc).lower():
                raise
            db.rollback()
            if attempt == 2:
                raise
            time.sleep(0.15 * (attempt + 1))
            logger.warning(
                "hard_delete_deadlock_retry item_id=%s attempt=%d", item_id, attempt + 1
            )


def _same_invoice_merge_key(row: DocumentInvoice) -> tuple[str, str, str, str, str]:
    return (
        str(row.sender_type or "").strip().lower(),
        str(row.sender_reference_id or "").strip().lower(),
        str(row.invoice_nr or "").strip().lower(),
        str(row.invoice_date.isoformat() if row.invoice_date else ""),
        str(row.value_gross_euro if row.value_gross_euro is not None else ""),
    )


def _merge_pdf_files(*, source_paths: list[Path], target_path: Path) -> bool:
    if len(source_paths) < 2:
        return False
    try:
        from pypdf import PdfReader, PdfWriter  # type: ignore
    except Exception:
        return False
    writer = PdfWriter()
    added_pages = 0
    for source in source_paths:
        if not source.exists() or source.suffix.lower() != ".pdf":
            continue
        try:
            reader = PdfReader(str(source))
            for page in reader.pages:
                writer.add_page(page)
                added_pages += 1
        except Exception:
            continue
    if added_pages <= 0:
        return False
    target_path.parent.mkdir(parents=True, exist_ok=True)
    with target_path.open("wb") as handle:
        writer.write(handle)
    return True


def _auto_merge_committed_invoice_documents_for_stage_item(db: Session, *, stage_item_id: UUID) -> dict[str, int]:
    rows = db.execute(
        select(DocumentInvoice, Document)
        .join(Document, Document.id == DocumentInvoice.document_id)
        .where(
            DocumentInvoice.deleted_at.is_(None),
            DocumentInvoice.source_stage_item_id == stage_item_id,
            Document.deleted_at.is_(None),
        )
        .order_by(Document.created_at.asc())
    ).all()
    grouped: dict[tuple[str, str, str, str, str], list[tuple[DocumentInvoice, Document]]] = {}
    for invoice_row, document_row in rows:
        key = _same_invoice_merge_key(invoice_row)
        # Auto merge only for strict 100% key matches with mandatory business keys.
        if not key[2] or not key[3]:
            continue
        grouped.setdefault(key, []).append((invoice_row, document_row))
    merged_groups = 0
    merged_docs = 0
    for _key, entries in grouped.items():
        if len(entries) < 2:
            continue
        primary_invoice, primary_doc = entries[0]
        source_paths = [Path(str(doc.file_path or "")) for _inv, doc in entries]
        if not all(path.exists() and path.suffix.lower() == ".pdf" for path in source_paths):
            continue
        primary_path = source_paths[0]
        target_path = primary_path.with_name(f"{primary_path.stem}_merged.pdf")
        i = 1
        while target_path.exists():
            target_path = primary_path.with_name(f"{primary_path.stem}_merged_{i:02d}.pdf")
            i += 1
        if not _merge_pdf_files(source_paths=source_paths, target_path=target_path):
            continue
        merged_bytes = target_path.read_bytes()
        primary_doc.file_path = str(target_path)
        primary_doc.new_filename = target_path.name
        primary_doc.size_bytes = target_path.stat().st_size
        primary_doc.content_hash = _file_hash(merged_bytes)
        primary_doc.sharepoint_copy_status = "pending"
        primary_doc.sharepoint_item_id = None
        primary_doc.sharepoint_copy_next_retry_at = None
        primary_doc.sharepoint_copy_last_error = None
        primary_doc.notes = f"{(primary_doc.notes or '').strip()} | merged_pages={len(entries)}".strip(" |")
        primary_invoice.notes = f"{(primary_invoice.notes or '').strip()} | merged_pages={len(entries)}".strip(" |")
        now = datetime.now(UTC)
        for secondary_invoice, secondary_doc in entries[1:]:
            secondary_invoice.deleted_at = now
            secondary_doc.deleted_at = now
            merged_docs += 1
        merged_groups += 1
    return {"merged_groups": int(merged_groups), "merged_docs": int(merged_docs)}


def merge_invoice_documents_manual(
    db: Session,
    *,
    document_ids: list[UUID],
    primary_document_id: UUID | None = None,
) -> dict[str, Any]:
    ids = [UUID(str(x)) for x in document_ids if str(x).strip()]
    if len(ids) < 2:
        raise ValueError("at_least_two_documents_required")
    rows = db.execute(
        select(DocumentInvoice, Document)
        .join(Document, Document.id == DocumentInvoice.document_id)
        .where(
            DocumentInvoice.deleted_at.is_(None),
            Document.deleted_at.is_(None),
            DocumentInvoice.document_id.in_(ids),
        )
        .order_by(Document.created_at.asc())
    ).all()
    if len(rows) < 2:
        raise ValueError("documents_not_found_or_not_invoices")
    by_doc_id = {doc.id: (inv, doc) for inv, doc in rows}
    selected_primary_id = primary_document_id or rows[0][1].id
    if selected_primary_id not in by_doc_id:
        raise ValueError("primary_document_not_in_selection")
    primary_invoice, primary_doc = by_doc_id[selected_primary_id]
    ordered_entries = [by_doc_id[selected_primary_id]] + [entry for entry in rows if entry[1].id != selected_primary_id]
    source_paths = [Path(str(doc.file_path or "")) for _inv, doc in ordered_entries]
    if not all(path.exists() and path.suffix.lower() == ".pdf" for path in source_paths):
        raise ValueError("all_documents_must_be_existing_pdfs")
    primary_path = source_paths[0]
    target_path = primary_path.with_name(f"{primary_path.stem}_manual_merged.pdf")
    i = 1
    while target_path.exists():
        target_path = primary_path.with_name(f"{primary_path.stem}_manual_merged_{i:02d}.pdf")
        i += 1
    if not _merge_pdf_files(source_paths=source_paths, target_path=target_path):
        raise ValueError("manual_merge_failed")
    merged_bytes = target_path.read_bytes()
    primary_doc.file_path = str(target_path)
    primary_doc.new_filename = target_path.name
    primary_doc.size_bytes = target_path.stat().st_size
    primary_doc.content_hash = _file_hash(merged_bytes)
    primary_doc.sharepoint_copy_status = "pending"
    primary_doc.sharepoint_item_id = None
    primary_doc.sharepoint_copy_next_retry_at = None
    primary_doc.sharepoint_copy_last_error = None
    primary_doc.notes = f"{(primary_doc.notes or '').strip()} | manual_merged_pages={len(ordered_entries)}".strip(" |")
    primary_invoice.notes = f"{(primary_invoice.notes or '').strip()} | manual_merged_pages={len(ordered_entries)}".strip(" |")
    now = datetime.now(UTC)
    merged_count = 1
    for secondary_invoice, secondary_doc in ordered_entries[1:]:
        secondary_invoice.deleted_at = now
        secondary_doc.deleted_at = now
        merged_count += 1
    db.commit()
    return {
        "merged_document_id": str(primary_doc.id),
        "merged_file_path": str(primary_doc.file_path),
        "merged_count": int(merged_count),
    }


def _commit_stage_item_strict(
    db: Session,
    *,
    item: MailStageItem,
) -> dict[str, Any]:
    if item.processing_state != "staged":
        raise ValueError("item_not_staged")
    attachments = db.execute(
        select(MailStageAttachment).where(
            MailStageAttachment.mail_stage_item_id == item.id,
            MailStageAttachment.deleted_at.is_(None),
            _commit_included_attachment_clause(),
        )
    ).scalars().all()
    _resolve_commit_entity_if_needed(db, item=item, attachments=attachments)
    _validate_confirmable(db, item)
    if item.prematch_entity_id:
        item, _event = apply_stage_item_action(
            db,
            item_id=item.id,
            action_type="link_entity",
            payload={
                "entity_id": item.prematch_entity_id,
                "entity_kind": item.entity_kind,
                "label": item.prematch_label,
            },
            auto_commit=False,
        )
    else:
        item.matching_status = "needs_review"
    invoice_sync = _sync_invoice_documents_from_stage_item(db, item=item, attachments=attachments)
    blocked_syncs = list(invoice_sync.get("blocked_syncs") or [])
    duplicate_skips = list(invoice_sync.get("duplicate_skips") or [])
    if blocked_syncs:
        first = blocked_syncs[0]
        return {
            "status": "commit_blocked",
            "message": str(first.get("message") or "commit_not_eligible"),
            "existing_invoice_id": None,
            "edge_case_report": dict(first.get("edge_case_report") or {}),
        }
    _sync_invoice_attachment_documents_from_stage_item(db, item=item, attachments=attachments)
    _sync_timesheet_documents_from_stage_item(db, item=item, attachments=attachments)
    _sync_contract_documents_from_stage_item(db, item=item, attachments=attachments)
    _sync_order_documents_from_stage_item(db, item=item, attachments=attachments)
    _sync_bank_statement_documents_from_stage_item(db, item=item, attachments=attachments)
    _sync_customer_documents_from_stage_item(db, item=item, attachments=attachments)
    _sync_non_invoice_documents_from_stage_item(db, item=item, attachments=attachments)
    item.committed_at = datetime.now(UTC)
    _upsert_documents_email_projection(db, item=item, attachments=attachments)
    process_pending_sharepoint_invoice_copies(db, limit=10)
    process_pending_sharepoint_order_copies(db, limit=10)
    process_pending_sharepoint_contract_copies(db, limit=10)
    process_pending_sharepoint_bank_statement_copies(db, limit=10)
    _cleanup_mail_to_classify_on_commit(db, mailbox=item.mailbox, message_id=item.message_id)
    if item.run_id and item.message_id:
        _live_mail_upsert(
            run_id=item.run_id,
            mailbox=item.mailbox,
            message_id=item.message_id,
            subject=item.subject,
            sender=item.sender_email or item.sender_name,
            received_at=str(item.received_at or "").strip() or None,
            mail_state="already_committed",
            in_stage=False,
            clear_stage_item_id=True,
            stage_match_reason="stage_committed",
        )
    stage_paths = _collect_stage_attachment_paths(db, item_id=item.id)
    _hard_delete_stage_runtime_data(db, item_id=item.id)
    _cleanup_stage_files(stage_paths)
    if duplicate_skips:
        first = duplicate_skips[0]
        return {
            "status": "duplicate_skipped",
            "message": str(first.get("message") or "Duplikat in Rechnungsliste"),
            "existing_invoice_id": str(first.get("existing_invoice_id") or "") or None,
        }
    return {
        "status": "committed",
        "message": None,
        "existing_invoice_id": None,
    }


def confirm_stage_item(
    db: Session,
    *,
    item_id: UUID,
    only_ready: bool = True,
    min_matching_score: float | None = None,
    allow_manual_without_ocr: bool = False,
) -> tuple[MailStageItem, MailStageActionEvent]:
    del item_id, only_ready, min_matching_score, allow_manual_without_ocr
    raise ValueError("confirm_path_disabled_use_commit_batch")


def batch_confirm_stage_items(
    db: Session,
    *,
    item_ids: list[UUID],
    batch_size: int = 50,
    only_ready: bool = True,
    min_matching_score: float | None = None,
    allow_manual_without_ocr: bool = False,
) -> dict[str, Any]:
    del item_ids, batch_size, only_ready, min_matching_score, allow_manual_without_ocr
    raise ValueError("confirm_path_disabled_use_commit_batch")


def batch_commit_stage_items(
    db: Session,
    *,
    item_ids: list[UUID],
    batch_size: int = 50,
) -> dict[str, Any]:
    ids = [UUID(str(i)) for i in item_ids]
    if not ids:
        return {
            "total_requested": 0,
            "total_processed": 0,
            "total_failed": 0,
            "remaining": 0,
            "chunks": [],
            "item_results": [],
        }

    chunks: list[dict[str, Any]] = []
    item_results: list[dict[str, Any]] = []
    total_processed = 0
    total_failed = 0
    step = max(1, min(batch_size, 100))
    for batch_index, start in enumerate(range(0, len(ids), step), start=1):
        sub_ids = ids[start : start + step]
        rows = db.execute(
            select(MailStageItem).where(
                MailStageItem.id.in_(sub_ids),
                MailStageItem.deleted_at.is_(None),
            )
        ).scalars().all()
        rows_by_id = {row.id: row for row in rows}
        processed = 0
        failed = 0
        failed_item_ids: list[str] = []
        failed_reasons: dict[str, str] = {}

        for sub_id in sub_ids:
            row = rows_by_id.get(sub_id)
            if row is None:
                failed += 1
                sub_id_str = str(sub_id)
                failed_item_ids.append(sub_id_str)
                failed_reasons[sub_id_str] = "stage_item_not_found"
                item_results.append(
                    {
                        "stage_item_id": sub_id_str,
                        "status": "failed",
                        "message": "stage_item_not_found",
                        "existing_invoice_id": None,
                    }
                )
                continue
            try:
                stage_item_id = row.id
                commit_result = _commit_stage_item_strict(db, item=row)
                status = str(commit_result.get("status") or "committed")
                if status == "commit_blocked":
                    db.rollback()
                    failed += 1
                    row_id_str = str(row.id)
                    failed_item_ids.append(row_id_str)
                    failed_reasons[row_id_str] = str(commit_result.get("message") or "commit_not_eligible")
                    item_results.append(
                        {
                            "stage_item_id": row_id_str,
                            "status": "commit_blocked",
                            "message": commit_result.get("message"),
                            "existing_invoice_id": commit_result.get("existing_invoice_id"),
                            "edge_case_report": commit_result.get("edge_case_report"),
                        }
                    )
                    continue
                db.commit()
                try:
                    _auto_merge_committed_invoice_documents_for_stage_item(db, stage_item_id=stage_item_id)
                    db.commit()
                except Exception:
                    db.rollback()
                processed += 1
                item_results.append(
                    {
                        "stage_item_id": str(stage_item_id),
                        "status": str(commit_result.get("status") or "committed"),
                        "message": commit_result.get("message"),
                        "existing_invoice_id": commit_result.get("existing_invoice_id"),
                    }
                )
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                failed += 1
                row_id_str = str(row.id)
                failed_item_ids.append(row_id_str)
                failed_reasons[row_id_str] = str(exc)[:400]
                item_results.append(
                    {
                        "stage_item_id": row_id_str,
                        "status": "failed",
                        "message": str(exc)[:400],
                        "existing_invoice_id": None,
                    }
                )
        chunks.append(
            {
                "batch_index": batch_index,
                "requested": len(sub_ids),
                "processed": processed,
                "failed": failed,
                "failed_item_ids": failed_item_ids,
                "failed_reasons": failed_reasons,
            }
        )
        total_processed += processed
        total_failed += failed

    out = {
        "total_requested": len(ids),
        "total_processed": int(total_processed),
        "total_failed": int(total_failed),
        "chunks": chunks,
    }
    chunks = [
        {
            "batch_index": chunk.get("batch_index", 0),
            "requested": chunk.get("requested", 0),
            "processed": chunk.get("processed", 0),
            "failed": chunk.get("failed", 0),
            "failed_item_ids": chunk.get("failed_item_ids", []),
            "failed_reasons": chunk.get("failed_reasons", {}),
        }
        for chunk in out.get("chunks", [])
    ]
    remaining = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "staged",
            )
        ).scalar_one()
        or 0
    )
    return {
        "total_requested": int(out.get("total_requested", 0)),
        "total_processed": int(out.get("total_processed", 0)),
        "total_failed": int(out.get("total_failed", 0)),
        "remaining": int(remaining),
        "chunks": chunks,
        "item_results": item_results,
    }


def list_mail_archive(
    db: Session,
    *,
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    processing_state: str | None = None,
    run_id: UUID | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    del run_id
    stmt = select(DocumentsEmail).where(
        DocumentsEmail.deleted_at.is_(None),
        DocumentsEmail.processing_state.in_(["matched_confirmed", "committed"]),
    )
    if classification_type:
        normalized = _effective_doc_type_code(classification_type)
        aliases = _classification_aliases(normalized)
        stmt = stmt.where(DocumentsEmail.classification_type.in_(aliases))
    if entity_kind:
        stmt = stmt.where(DocumentsEmail.entity_kind == entity_kind)
    if processing_state:
        stmt = stmt.where(DocumentsEmail.processing_state == processing_state)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                DocumentsEmail.subject.ilike(needle),
                DocumentsEmail.sender_name.ilike(needle),
                DocumentsEmail.sender_email.ilike(needle),
                DocumentsEmail.body_text.ilike(needle),
            )
        )
    stmt = stmt.order_by(DocumentsEmail.created_at.desc()).limit(max(1, min(limit, 1000)))
    rows = db.execute(stmt).scalars().all()
    valid_codes = _valid_document_type_codes(db)
    out: list[dict[str, Any]] = []
    for row in rows:
        normalized_code = _effective_doc_type_code(str(row.classification_type or ""))
        if normalized_code not in valid_codes:
            continue
        out.append(
            {
                "id": row.id,
                "message_id_o365": row.message_id_o365,
                "internet_message_id": row.internet_message_id,
                "message_folder": row.folder_path,
                "message_sender_email": row.sender_email,
                "message_sender_name": row.sender_name,
                "message_subject": row.subject,
                "message_text": row.body_text,
                "message_mailbox": row.mailbox,
                "classification_type": row.classification_type,
                "entity_kind": row.entity_kind,
                "matching_score": row.matching_score,
                "matching_quality": None,
                "processing_state": row.processing_state,
                "committed_at": row.updated_at,
                "source_stage_item_id": None,
                "created_at": row.created_at,
            }
        )
    return out


def list_mailbox_folders(
    db: Session,
    *,
    mailbox: str | None = None,
) -> list[DocumentsEmailFolder]:
    stmt = select(DocumentsEmailFolder).where(DocumentsEmailFolder.deleted_at.is_(None))
    if mailbox:
        stmt = stmt.where(DocumentsEmailFolder.mailbox == mailbox)
    stmt = stmt.order_by(DocumentsEmailFolder.relative_path.asc())
    return db.execute(stmt).scalars().all()


def _documents_email_attachment_count(db: Session, *, email_id: UUID) -> int:
    return int(
        db.execute(
            select(func.count(DocumentsEmailAttachment.id)).where(
                DocumentsEmailAttachment.email_id == email_id,
                DocumentsEmailAttachment.deleted_at.is_(None),
            )
        ).scalar_one()
        or 0
    )


def _mailbox_message_has_attachments(db: Session, email: DocumentsEmail) -> bool:
    attachment_count = _documents_email_attachment_count(db, email_id=email.id)
    return bool(attachment_count > 0 or email.has_attachments)


def _mailbox_messages_with_attachment_classification(
    db: Session,
    *,
    code: str,
) -> Any:
    normalized = _effective_doc_type_code(code)
    aliases = _classification_aliases(normalized)
    doc_type_ids = db.execute(
        select(DocumentType.id).where(
            DocumentType.code.in_(aliases),
            DocumentType.deleted_at.is_(None),
        )
    ).scalars().all()
    if not doc_type_ids:
        return select(DocumentsEmail.id).where(False)
    via_document = (
        select(DocumentsEmailAttachment.email_id)
        .join(Document, Document.id == DocumentsEmailAttachment.document_id)
        .where(
            DocumentsEmailAttachment.deleted_at.is_(None),
            Document.deleted_at.is_(None),
            Document.document_type_id.in_(doc_type_ids),
        )
    )
    via_invoice_hash = (
        select(DocumentsEmailAttachment.email_id)
        .join(
            DocumentInvoice,
            DocumentInvoice.content_hash == DocumentsEmailAttachment.file_hash,
        )
        .join(Document, Document.id == DocumentInvoice.document_id)
        .where(
            DocumentsEmailAttachment.deleted_at.is_(None),
            DocumentInvoice.deleted_at.is_(None),
            Document.deleted_at.is_(None),
            Document.document_type_id.in_(doc_type_ids),
        )
    )
    return via_document.union(via_invoice_hash)


def _mailbox_messages_stmt(
    db: Session,
    *,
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
):
    stmt = select(DocumentsEmail).where(
        DocumentsEmail.deleted_at.is_(None),
        DocumentsEmail.processing_state.in_(["matched_confirmed", "committed"]),
    )
    if mailbox:
        stmt = stmt.where(DocumentsEmail.mailbox == mailbox)
    if folder_id:
        stmt = stmt.where(DocumentsEmail.folder_id_o365 == folder_id)
    effective_classification = classification_type or mail_type_code
    if effective_classification:
        normalized = _effective_doc_type_code(effective_classification)
        aliases = _classification_aliases(normalized)
        stmt = stmt.where(DocumentsEmail.classification_type.in_(aliases))
    if attachment_classification_code:
        attachment_email_ids = _mailbox_messages_with_attachment_classification(
            db,
            code=attachment_classification_code,
        )
        stmt = stmt.where(DocumentsEmail.id.in_(attachment_email_ids))
    if entity_kind:
        stmt = stmt.where(DocumentsEmail.entity_kind == entity_kind)
    if date_from:
        stmt = stmt.where(DocumentsEmail.message_date >= date_from)
    if date_to:
        stmt = stmt.where(DocumentsEmail.message_date <= date_to)
    if has_attachments is True:
        attachment_exists = (
            select(DocumentsEmailAttachment.id)
            .where(
                DocumentsEmailAttachment.email_id == DocumentsEmail.id,
                DocumentsEmailAttachment.deleted_at.is_(None),
            )
            .exists()
        )
        stmt = stmt.where(or_(DocumentsEmail.has_attachments.is_(True), attachment_exists))
    elif has_attachments is False:
        attachment_exists = (
            select(DocumentsEmailAttachment.id)
            .where(
                DocumentsEmailAttachment.email_id == DocumentsEmail.id,
                DocumentsEmailAttachment.deleted_at.is_(None),
            )
            .exists()
        )
        stmt = stmt.where(DocumentsEmail.has_attachments.is_(False), ~attachment_exists)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                DocumentsEmail.subject.ilike(needle),
                DocumentsEmail.sender_name.ilike(needle),
                DocumentsEmail.sender_email.ilike(needle),
                DocumentsEmail.body_text.ilike(needle),
            )
        )
    return stmt


def count_mailbox_messages(
    db: Session,
    *,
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
) -> int:
    stmt = _mailbox_messages_stmt(
        db,
        mailbox=mailbox,
        folder_id=folder_id,
        q=q,
        classification_type=classification_type,
        mail_type_code=mail_type_code,
        attachment_classification_code=attachment_classification_code,
        entity_kind=entity_kind,
        date_from=date_from,
        date_to=date_to,
        has_attachments=has_attachments,
    )
    return int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)


def list_mailbox_messages(
    db: Session,
    *,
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
) -> list[DocumentsEmail]:
    stmt = _mailbox_messages_stmt(
        db,
        mailbox=mailbox,
        folder_id=folder_id,
        q=q,
        classification_type=classification_type,
        mail_type_code=mail_type_code,
        attachment_classification_code=attachment_classification_code,
        entity_kind=entity_kind,
        date_from=date_from,
        date_to=date_to,
        has_attachments=has_attachments,
    )
    stmt = stmt.order_by(DocumentsEmail.message_date.desc(), DocumentsEmail.created_at.desc())
    stmt = stmt.limit(max(1, min(limit, 1000))).offset(max(0, int(offset)))
    rows = db.execute(stmt).scalars().all()
    for row in rows:
        row.has_attachments = _mailbox_message_has_attachments(db, row)
    return rows


def list_mailbox_threads(
    db: Session,
    *,
    mailbox: str | None = None,
    folder_id: str | None = None,
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    limit: int = 200,
) -> list[DocumentsEmailThread]:
    sub = select(DocumentsEmail.thread_key).where(
        DocumentsEmail.deleted_at.is_(None),
        DocumentsEmail.processing_state.in_(["matched_confirmed", "committed"]),
    )
    if mailbox:
        sub = sub.where(DocumentsEmail.mailbox == mailbox)
    if folder_id:
        sub = sub.where(DocumentsEmail.folder_id_o365 == folder_id)
    if classification_type:
        normalized = _effective_doc_type_code(classification_type)
        aliases = _classification_aliases(normalized)
        sub = sub.where(DocumentsEmail.classification_type.in_(aliases))
    if entity_kind:
        sub = sub.where(DocumentsEmail.entity_kind == entity_kind)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        sub = sub.where(
            or_(
                DocumentsEmail.subject.ilike(needle),
                DocumentsEmail.sender_name.ilike(needle),
                DocumentsEmail.sender_email.ilike(needle),
                DocumentsEmail.body_text.ilike(needle),
            )
        )
    sub = sub.distinct()

    stmt = select(DocumentsEmailThread).where(
        DocumentsEmailThread.deleted_at.is_(None),
        DocumentsEmailThread.thread_key.in_(sub),
    )
    if mailbox:
        stmt = stmt.where(DocumentsEmailThread.mailbox == mailbox)
    stmt = stmt.order_by(DocumentsEmailThread.last_message_date.desc(), DocumentsEmailThread.created_at.desc())
    stmt = stmt.limit(max(1, min(limit, 1000)))
    return db.execute(stmt).scalars().all()


def get_mailbox_thread_detail(
    db: Session,
    *,
    thread_key: str,
    mailbox: str | None = None,
) -> tuple[DocumentsEmailThread, list[DocumentsEmail]]:
    thread_stmt = select(DocumentsEmailThread).where(
        DocumentsEmailThread.deleted_at.is_(None),
        DocumentsEmailThread.thread_key == thread_key,
    )
    if mailbox:
        thread_stmt = thread_stmt.where(DocumentsEmailThread.mailbox == mailbox)
    thread = db.execute(thread_stmt).scalar_one_or_none()
    if not thread:
        raise ValueError("thread_not_found")
    msg_stmt = select(DocumentsEmail).where(
        DocumentsEmail.deleted_at.is_(None),
        DocumentsEmail.thread_key == thread.thread_key,
        DocumentsEmail.processing_state.in_(["matched_confirmed", "committed"]),
    )
    if mailbox:
        msg_stmt = msg_stmt.where(DocumentsEmail.mailbox == mailbox)
    messages = db.execute(
        msg_stmt.order_by(DocumentsEmail.message_date.asc(), DocumentsEmail.created_at.asc())
    ).scalars().all()
    return thread, messages


_MAILBOX_COMPOSE_ROOT = Path(get_settings().documents_storage_root).parent / "mailbox-compose"
_MAILBOX_COMPOSE_MAX_BYTES = 25 * 1024 * 1024


def _normalize_email_list(values: list[str] | None) -> list[str]:
    out: list[str] = []
    for raw in values or []:
        email = str(raw or "").strip()
        if email and email not in out:
            out.append(email)
    return out


def get_mailbox_message_detail(
    db: Session,
    *,
    email_id: UUID,
    mailbox: str | None = None,
) -> DocumentsEmail:
    stmt = select(DocumentsEmail).where(
        DocumentsEmail.id == email_id,
        DocumentsEmail.deleted_at.is_(None),
    )
    if mailbox:
        stmt = stmt.where(DocumentsEmail.mailbox == mailbox)
    row = db.execute(stmt).scalar_one_or_none()
    if row is None:
        raise ValueError("message_not_found")
    return row


def resolve_mailbox_attachment_target(
    db: Session,
    att: DocumentsEmailAttachment,
    *,
    email_classification: str | None = None,
) -> dict[str, Any]:
    document: Document | None = None
    invoice: DocumentInvoice | None = None
    classification_type: str | None = _effective_doc_type_code(email_classification) or None
    if att.document_id:
        document = db.get(Document, att.document_id)
        if document is not None and document.deleted_at is not None:
            document = None
        if document is not None:
            invoice = db.execute(
                select(DocumentInvoice)
                .where(
                    DocumentInvoice.document_id == att.document_id,
                    DocumentInvoice.deleted_at.is_(None),
                )
                .limit(1)
            ).scalar_one_or_none()
    viewer_kind = "invoice" if invoice else "document" if document else "raw"
    storage_data_table = "documents_invoices" if invoice else "documents" if document else None
    storage_ref_id = invoice.id if invoice else document.id if document else None
    return {
        "viewer_kind": viewer_kind,
        "storage_data_table": storage_data_table,
        "storage_ref_id": storage_ref_id,
        "document_id": document.id if document else att.document_id,
        "classification_type": classification_type,
        "invoice_row": invoice,
        "document_row": document,
    }


def enrich_mailbox_attachment_read(
    db: Session,
    att: DocumentsEmailAttachment,
    *,
    email_classification: str | None = None,
) -> dict[str, Any]:
    target = resolve_mailbox_attachment_target(
        db,
        att,
        email_classification=email_classification,
    )
    return {
        "id": att.id,
        "attachment_name": att.attachment_name,
        "mime_type": att.mime_type,
        "size_bytes": att.size_bytes,
        "file_hash": att.file_hash,
        "document_id": target.get("document_id"),
        "storage_data_table": target.get("storage_data_table"),
        "storage_ref_id": target.get("storage_ref_id"),
        "classification_type": target.get("classification_type"),
        "viewer_kind": target.get("viewer_kind"),
    }


def build_mailbox_message_detail_response(
    db: Session,
    *,
    email_id: UUID,
    mailbox: str | None = None,
) -> dict[str, Any]:
    email = get_mailbox_message_detail(db, email_id=email_id, mailbox=mailbox)
    attachments = db.execute(
        select(DocumentsEmailAttachment)
        .where(
            DocumentsEmailAttachment.email_id == email.id,
            DocumentsEmailAttachment.deleted_at.is_(None),
        )
        .order_by(DocumentsEmailAttachment.created_at.asc())
    ).scalars().all()
    matches = db.execute(
        select(DocumentsEmailMatch)
        .where(
            DocumentsEmailMatch.email_id == email.id,
            DocumentsEmailMatch.deleted_at.is_(None),
        )
        .order_by(DocumentsEmailMatch.is_primary.desc(), DocumentsEmailMatch.created_at.asc())
    ).scalars().all()
    recipients = db.execute(
        select(DocumentsEmailRecipient)
        .where(
            DocumentsEmailRecipient.email_id == email.id,
            DocumentsEmailRecipient.deleted_at.is_(None),
        )
        .order_by(DocumentsEmailRecipient.recipient_type.asc())
    ).scalars().all()
    return {
        "id": email.id,
        "mailbox": email.mailbox,
        "message_id_o365": email.message_id_o365,
        "internet_message_id": email.internet_message_id,
        "conversation_id": email.conversation_id,
        "thread_key": email.thread_key,
        "folder_id_o365": email.folder_id_o365,
        "folder_path": email.folder_path,
        "direction": email.direction,
        "sender_email": email.sender_email,
        "sender_name": email.sender_name,
        "subject": email.subject,
        "message_date": email.message_date,
        "has_attachments": bool(email.has_attachments),
        "classification_type": email.classification_type,
        "entity_kind": email.entity_kind,
        "matching_score": email.matching_score,
        "processing_state": email.processing_state,
        "body_text": email.body_text,
        "body_html": email.body_html,
        "received_at": email.received_at,
        "sent_at": email.sent_at,
        "attachments": [
            enrich_mailbox_attachment_read(db, att, email_classification=email.classification_type)
            for att in attachments
        ],
        "matches": [
            {
                "id": match.id,
                "entity_type": match.entity_type,
                "entity_id": match.entity_id,
                "confidence": match.confidence,
                "reason": match.reason,
                "is_primary": bool(match.is_primary),
            }
            for match in matches
        ],
        "recipients": [
            {
                "id": recipient.id,
                "recipient_type": recipient.recipient_type,
                "recipient_email": recipient.recipient_email,
                "recipient_name": recipient.recipient_name,
            }
            for recipient in recipients
        ],
    }


def resolve_mailbox_attachment_file(
    db: Session,
    *,
    email_id: UUID,
    attachment_id: UUID,
) -> tuple[str, str, str | None]:
    from app.services.document_file_resolver import resolve_mailbox_attachment_file as _resolve_att

    email = get_mailbox_message_detail(db, email_id=email_id)
    att = db.get(DocumentsEmailAttachment, attachment_id)
    if att is None or att.deleted_at is not None or att.email_id != email.id:
        raise ValueError("attachment_not_found")
    target = resolve_mailbox_attachment_target(
        db,
        att,
        email_classification=email.classification_type,
    )
    resolved = _resolve_att(
        db,
        att,
        viewer_kind=str(target.get("viewer_kind") or "raw"),
        storage_ref_id=target.get("storage_ref_id"),
        document_id=target.get("document_id"),
        invoice_row=target.get("invoice_row"),
        document_row=target.get("document_row"),
    )
    if not resolved.path or not resolved.exists:
        raise ValueError("attachment_file_missing")
    return str(resolved.path), resolved.display_filename, resolved.mime_type


def store_mailbox_compose_upload(
    *,
    filename: str,
    payload: bytes,
    mime_type: str | None = None,
) -> dict[str, Any]:
    if len(payload) > _MAILBOX_COMPOSE_MAX_BYTES:
        raise ValueError("compose_upload_too_large")
    upload_id = str(uuid4())
    safe_name = Path(str(filename or "attachment.bin")).name
    target_dir = _MAILBOX_COMPOSE_ROOT / upload_id
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / safe_name
    target_path.write_bytes(payload)
    return {
        "upload_id": upload_id,
        "filename": safe_name,
        "mime_type": mime_type,
        "size_bytes": len(payload),
    }


def _load_mailbox_compose_attachment(upload_id: str) -> tuple[Path, str, str | None]:
    upload_dir = _MAILBOX_COMPOSE_ROOT / str(upload_id or "").strip()
    if not upload_dir.is_dir():
        raise ValueError("compose_upload_not_found")
    files = [p for p in upload_dir.iterdir() if p.is_file()]
    if not files:
        raise ValueError("compose_upload_not_found")
    path = files[0]
    return path, path.name, None


def send_mailbox_message(
    db: Session,
    *,
    mailbox: str,
    to: list[str],
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
    subject: str,
    body_text: str,
    body_html: str | None = None,
    document_type_code: str | None = None,
    entity_kind: str | None = None,
    attachment_upload_ids: list[str] | None = None,
) -> dict[str, Any]:
    del db, document_type_code, entity_kind
    to_addrs = _normalize_email_list(to)
    if not to_addrs:
        raise ValueError("send_to_required")
    attachments: list[dict[str, Any]] = []
    for upload_id in attachment_upload_ids or []:
        path, name, _mime = _load_mailbox_compose_attachment(upload_id)
        attachments.append(
            {
                "@odata.type": "#microsoft.graph.fileAttachment",
                "name": name,
                "contentBytes": base64.b64encode(path.read_bytes()).decode("ascii"),
            }
        )
    message: dict[str, Any] = {
        "subject": subject,
        "body": {
            "contentType": "HTML" if body_html else "Text",
            "content": body_html if body_html else (body_text or ""),
        },
        "toRecipients": [{"emailAddress": {"address": addr}} for addr in to_addrs],
    }
    cc_addrs = _normalize_email_list(cc)
    if cc_addrs:
        message["ccRecipients"] = [{"emailAddress": {"address": addr}} for addr in cc_addrs]
    bcc_addrs = _normalize_email_list(bcc)
    if bcc_addrs:
        message["bccRecipients"] = [{"emailAddress": {"address": addr}} for addr in bcc_addrs]
    if attachments:
        message["attachments"] = attachments
    GraphMailClient().send_mail(mailbox, message=message)
    return {"status": "sent", "email_id": None, "message": None}


def reply_mailbox_message(
    db: Session,
    *,
    email_id: UUID,
    mailbox: str,
    body_text: str,
    body_html: str | None = None,
    document_type_code: str | None = None,
    attachment_upload_ids: list[str] | None = None,
) -> dict[str, Any]:
    del document_type_code
    email = get_mailbox_message_detail(db, email_id=email_id, mailbox=mailbox)
    attachments: list[dict[str, Any]] = []
    for upload_id in attachment_upload_ids or []:
        path, name, _mime = _load_mailbox_compose_attachment(upload_id)
        attachments.append(
            {
                "@odata.type": "#microsoft.graph.fileAttachment",
                "name": name,
                "contentBytes": base64.b64encode(path.read_bytes()).decode("ascii"),
            }
        )
    GraphMailClient().reply_to_message(
        mailbox,
        email.message_id_o365,
        comment=body_text or "",
        comment_html=body_html,
        attachments=attachments or None,
    )
    return {"status": "sent", "email_id": email.id, "message": None}


def _normalize_order_meta(data: dict[str, Any]) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    for key in ORDER_PREFILL_FIELDS:
        value = data.get(key)
        if value is None:
            continue
        text_value = str(value).strip()
        meta[key] = text_value or None
    direction = str(data.get("direction") or "").strip().lower()
    if direction in {"received", "sent"}:
        meta["direction"] = direction
    lines = data.get("lines")
    if isinstance(lines, list):
        clean_lines: list[dict[str, Any]] = []
        for idx, raw in enumerate(lines, start=1):
            if not isinstance(raw, dict):
                continue
            entry = {k: raw.get(k) for k in (
                "position", "description", "quantity", "unit",
                "delivery_date", "unit_price", "total_price",
            ) if str(raw.get(k) or "").strip()}
            if entry:
                entry["line_no"] = int(raw.get("line_no") or idx)
                clean_lines.append(entry)
        meta["lines"] = clean_lines
    return meta


def _normalize_contract_meta(data: dict[str, Any]) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    for key in CONTRACT_PREFILL_FIELDS:
        value = data.get(key)
        if value is None:
            continue
        text_value = str(value).strip()
        meta[key] = text_value or None
    subtype = str(data.get("contract_subtype") or "").strip().lower()
    if subtype in CONTRACT_DOC_TYPE_CODES:
        meta["contract_subtype"] = subtype
    signature = str(data.get("signature_status") or "").strip().lower()
    if signature in {"signed", "unsigned", "unknown"}:
        meta["signature_status"] = signature
    return meta


def upsert_contract_for_stage_attachment(
    db: Session,
    *,
    attachment_id: UUID,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Persist manual contract edits (contract_meta_manual) + refresh the preview.

    Commit to ``documents_contracts`` happens later via ``commit_for_doctype`` in the
    batch commit flow; this only stores user overrides so they survive and feed the
    preview/commit.
    """
    att = db.get(MailStageAttachment, attachment_id)
    if not att or att.deleted_at is not None:
        raise ValueError("Attachment not found")
    item = db.get(MailStageItem, att.mail_stage_item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")
    features = dict(att.extracted_features or {})
    features["contract_meta_manual"] = _normalize_contract_meta(payload or {})
    meta_code = str(payload.get("document_type_code") or payload.get("classification_type") or "").strip()
    if meta_code:
        att.extracted_classification = meta_code
        features["classification_hint"] = meta_code
    att.extracted_features = features
    _refresh_attachment_preview_cache(db, item=item, att=att)
    _recompute_item_classification_aggregate(db, item)
    db.commit()
    db.refresh(att)
    return {"ok": True, "preview": build_attachment_contract_preview(item, att)}


def upsert_order_for_stage_attachment(
    db: Session,
    *,
    attachment_id: UUID,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Persist manual Bestellung edits (order_meta_manual) + refresh the preview.

    Commit to ``documents_orders`` happens later via ``commit_for_doctype`` in the
    batch commit flow; this only stores user overrides so they survive and feed the
    preview/commit.
    """
    att = db.get(MailStageAttachment, attachment_id)
    if not att or att.deleted_at is not None:
        raise ValueError("Attachment not found")
    item = db.get(MailStageItem, att.mail_stage_item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")
    features = dict(att.extracted_features or {})
    features["order_meta_manual"] = _normalize_order_meta(payload or {})
    meta_code = str(payload.get("document_type_code") or payload.get("classification_type") or "").strip()
    if meta_code:
        att.extracted_classification = meta_code
        features["classification_hint"] = meta_code
    att.extracted_features = features
    _refresh_attachment_preview_cache(db, item=item, att=att)
    _recompute_item_classification_aggregate(db, item)
    db.commit()
    db.refresh(att)
    return {"ok": True, "preview": build_attachment_order_preview(item, att)}


def upsert_invoice_for_stage_attachment(
    db: Session,
    *,
    attachment_id: UUID,
    payload: dict[str, Any],
) -> dict[str, Any]:
    att = db.get(MailStageAttachment, attachment_id)
    if not att or att.deleted_at is not None:
        raise ValueError("Attachment not found")
    item = db.get(MailStageItem, att.mail_stage_item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")
    doc = db.execute(
        select(Document)
        .where(
            Document.content_hash == att.file_hash,
            Document.deleted_at.is_(None),
        )
        .order_by(Document.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if doc is None:
        effective_code = _effective_doc_type_code(_attachment_classification_code(att, item))
        if effective_code not in INVOICE_CLASSIFICATIONS:
            raise ValueError("Attachment is not classified as invoice")
        doc_type_code = CLASSIFICATION_TO_DOC_TYPE.get(effective_code) or effective_code
        doc_type_id = _resolve_document_type_id(db, doc_type_code or "")
        if not doc_type_id:
            raise ValueError("Invoice document type missing")
        file_path = Path(att.storage_path)
        if not file_path.exists():
            raise ValueError("Attachment file missing")
        target_path = _incoming_invoice_document_path(item, att, suggestion=payload)
        shutil.copy2(file_path, target_path)
        doc = Document(
            document_type_id=doc_type_id,
            file_path=str(target_path),
            original_filename=att.attachment_name,
            new_filename=target_path.name,
            mime_type=att.mime_type or "application/octet-stream",
            size_bytes=att.size_bytes,
            source=DocumentSource.email.value,
            owner_kind=OwnerKind.supplier.value if item.entity_kind == "lieferant" else OwnerKind.contractor.value,
            owner_id=UUID(item.prematch_entity_id) if item.prematch_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", item.prematch_entity_id) else None,
            content_hash=att.file_hash,
            ocr_text=att.ocr_text,
            translation_text_de=(att.extracted_features or {}).get("invoice_text_german")
            or (att.extracted_features or {}).get("translation_text_de"),
            review_status=ReviewStatus.classified.value,
            status=DocumentStatus.assigned.value,
            notes=f"mail_stage_item={item.id}",
        )
        db.add(doc)
        db.flush()
    else:
        if not doc.ocr_text and att.ocr_text:
            doc.ocr_text = att.ocr_text
        if not doc.translation_text_de:
            doc.translation_text_de = (att.extracted_features or {}).get("invoice_text_german") or (
                att.extracted_features or {}
            ).get("translation_text_de")
    payload = dict(payload or {})
    if not payload.get("invoices_text_original"):
        payload["invoices_text_original"] = (att.extracted_features or {}).get("invoices_text_original") or att.ocr_text
    if not payload.get("invoice_text_german"):
        payload["invoice_text_german"] = (att.extracted_features or {}).get("invoice_text_german") or (
            att.extracted_features or {}
        ).get("translation_text_de")
    if "policy_decision_version" not in payload:
        payload["policy_decision_version"] = "invoice-policy-v1"
    invoice_row = document_invoices.upsert_invoice_by_document_id(
        db,
        document_id=doc.id,
        payload=payload,
        source_stage_item_id=item.id,
    )
    _set_manual_override(item)
    invoice_cached, document_cached = _rebuild_invoice_preview_cache(item, att)
    prefill = dict(invoice_cached.get("prefill") or {})
    for key, value in payload.items():
        if key in INVOICE_AUTO_EXTRACTION_FIELDS or key in {"tax_id", "currency", "invoice_nr"}:
            if _has_prefill_value(value):
                prefill[key] = value
    invoice_cached["prefill"] = prefill
    invoice_cached["commit_eligible"] = True
    features = dict(att.extracted_features or {})
    features["invoice_preview_cached"] = invoice_cached
    features["document_preview_cached"] = document_cached
    att.extracted_features = features
    db.add(att)
    db.add(item)
    db.flush()
    return {
        "document_id": str(doc.id),
        "invoice_id": str(invoice_row.id),
    }


def upsert_invoice_attachment_for_stage_attachment(
    db: Session,
    *,
    attachment_id: UUID,
    payload: dict[str, Any],
) -> dict[str, Any]:
    from app.services import document_invoices_attachments

    att = db.get(MailStageAttachment, attachment_id)
    if att is None or att.deleted_at is not None:
        raise ValueError("Attachment not found")
    item = db.get(MailStageItem, att.mail_stage_item_id)
    if item is None or item.deleted_at is not None:
        raise ValueError("Stage item not found")
    effective_code = _effective_doc_type_code(_attachment_classification_code(att, item))
    if effective_code != "invoice_attachment":
        raise ValueError("Attachment is not classified as invoice_attachment")
    body = dict(payload or {})
    allowed_keys = set(INVOICE_ATTACHMENT_PREFILL_FIELDS) | {"line_items", "notes", "classification_status"}
    storage_payload: dict[str, Any] = {
        key: body[key]
        for key in allowed_keys
        if key in body
    }
    if not storage_payload.get("currency"):
        storage_payload["currency"] = "EUR"
    features = dict(att.extracted_features or {})
    text_de = features.get("translation_text_de") or att.ocr_text or ""
    storage_payload.setdefault(
        "ocr_text",
        features.get("invoices_text_original") or att.ocr_text,
    )
    storage_payload.setdefault("invoice_text_german", text_de)
    storage_payload["storage_data_table"] = "documents_invoices_attachments"
    storage_payload["content_hash"] = att.file_hash
    storage_payload["original_filename"] = att.attachment_name
    storage_payload["mime_type"] = att.mime_type
    storage_payload["size_bytes"] = att.size_bytes
    storage_payload["classification_status"] = str(
        body.get("classification_status") or "not_finalized"
    )
    storage_payload["mailbox"] = item.mailbox
    storage_payload["message_id_o365"] = item.message_id
    source_email_id = _lookup_documents_email_id(db, mailbox=item.mailbox, message_id=item.message_id)
    row = document_invoices_attachments.upsert_by_storage_payload(
        db,
        payload=storage_payload,
        source_stage_item_id=item.id,
        source_stage_attachment_id=att.id,
        source_email_id=source_email_id,
    )
    cached = dict(features.get("invoice_preview_cached") or {})
    cached["prefill"] = {
        key: storage_payload.get(key)
        for key in (*INVOICE_ATTACHMENT_PREFILL_FIELDS, "line_items", "notes")
        if storage_payload.get(key) is not None
    }
    features["invoice_preview_cached"] = cached
    att.extracted_features = features
    db.add(att)
    db.commit()
    db.refresh(row)
    return {
        "invoice_attachment_id": str(row.id),
        "invoice_id": str(row.invoice_id) if row.invoice_id else None,
        "invoice_nr": row.invoice_nr,
    }


def get_cron_state(db: Session, *, mailbox: str) -> MailStageMailboxState:
    return get_or_create_mailbox_state(db, mailbox=mailbox)


def patch_cron_state(
    db: Session,
    *,
    mailbox: str,
    cron_enabled: bool | None = None,
    cron_interval_minutes: int | None = None,
    next_run_at: datetime | None = None,
) -> MailStageMailboxState:
    row = get_or_create_mailbox_state(db, mailbox=mailbox)
    if cron_enabled is not None:
        row.cron_enabled = bool(cron_enabled)
    if cron_interval_minutes is not None:
        row.cron_interval_minutes = max(1, min(int(cron_interval_minutes), 1440))
    if next_run_at is not None:
        row.next_run_at = next_run_at
    elif row.cron_enabled and row.next_run_at is None:
        row.next_run_at = datetime.now(UTC) + timedelta(minutes=row.cron_interval_minutes)
    db.commit()
    db.refresh(row)
    return row


def build_stage_kpis(db: Session) -> dict[str, Any]:
    total_open = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "staged",
            )
        ).scalar_one()
        or 0
    )
    total_committed = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "committed",
            )
        ).scalar_one()
        or 0
    )
    total_discarded = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "discarded",
            )
        ).scalar_one()
        or 0
    )
    sonstiges_count = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "staged",
                MailStageItem.classification_type == "other",
            )
        ).scalar_one()
        or 0
    )
    matched_count = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.matching_status == "matched",
            )
        ).scalar_one()
        or 0
    )
    review_count = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.matching_status == "needs_review",
            )
        ).scalar_one()
        or 0
    )
    denominator = max(1, int(total_open + total_committed + total_discarded))
    return {
        "total_open": int(total_open),
        "total_committed": int(total_committed),
        "total_discarded": int(total_discarded),
        "sonstiges_count": int(sonstiges_count),
        "auto_match_rate": round(float(matched_count) / denominator, 4),
        "review_rate": round(float(review_count) / denominator, 4),
    }
