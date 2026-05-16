"""Stage-1 mailbox ingestion, classification and prematching."""
from __future__ import annotations

import hashlib
import logging
import re
import shutil
import unicodedata
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.contractor import Contractor
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.models.document import Document, DocumentType
from app.models.documents_email import (
    DocumentsEmail,
    DocumentsEmailAttachment,
    DocumentsEmailFolder,
    DocumentsEmailMatch,
    DocumentsEmailThread,
)
from app.models.mail_stage import (
    MailStageActionEvent,
    MailStageAttachment,
    MailStageItem,
    MailStageMailboxState,
    MailStageRun,
)
from app.models.mail_storage import MailStorage, MailStorageAttachment
from app.models.subcontractor_invoice_entry import SubcontractorInvoiceEntry
from app.models.supplier import Supplier
from app.models._base import DocumentSource, DocumentStatus, OwnerKind, ReviewStatus
from app.services.graph_mail import GraphMailClient
from app.services.text_extraction import extract_text_from_pdf_bytes, translate_to_german
from app.services import document_invoices
from app.services.document_import import REQUIRED_CODES as SHAREPOINT_REQUIRED_DOC_CODES

settings = get_settings()
logger = logging.getLogger(__name__)

ENTITY_KINDS = {"subunternehmer", "kunde", "mandant", "lieferant", "unknown"}
MATCHING_STATUSES = {"matched", "unmatched", "needs_review"}
RUN_STATUSES = {"queued", "running", "paused", "done", "failed", "cancelled"}
RUN_STALE_AFTER_SECONDS_DEFAULT = 90
ACTION_TYPES = {
    "link_entity",
    "create_subunternehmer",
    "create_kunde",
    "create_mandant",
    "create_lieferant",
    "create_kundenkontakt",
    "create_eingangsrechnung",
    "mark_mahnung",
    "mark_schein_processed",
}

READY_CLASSIFICATIONS = {
    "subcontractor_timesheet",
    "customer_timesheet",
    "subcontractor_invoice",
    "supplier_invoice",
    "purchase_order",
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
}

INVOICE_CLASSIFICATIONS = {
    "subcontractor_invoice",
    "supplier_invoice",
}

CLASSIFICATION_TO_DOC_TYPE = {
    "subcontractor_invoice": "subcontractor_invoice",
    "supplier_invoice": "supplier_invoice",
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
    "bestellung_kunde": "purchase_order",
    "scheine_subunternehmer": "other_proof",
    "mahnungseingang": "other_proof",
    "sonstiges": "other",
}

STORAGE_CONCEPT_GREEN = set(SHAREPOINT_REQUIRED_DOC_CODES + ["a1", "tax_certificate"])
STORAGE_CONCEPT_YELLOW = {
    "subcontractor_invoice",
    "supplier_invoice",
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


def _normalize(value: str | None) -> str:
    if not value:
        return ""
    s = unicodedata.normalize("NFKD", value.strip().lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", s)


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


def _effective_doc_type_code(classification_type: str | None) -> str:
    raw = (classification_type or "").strip()
    if not raw:
        return "other"
    return CLASSIFICATION_TO_DOC_TYPE.get(raw, raw)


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


def _split_person_name(value: str | None) -> tuple[str | None, str | None]:
    text = (value or "").strip()
    if not text:
        return None, None
    parts = [p for p in re.split(r"\s+", text) if p]
    if len(parts) == 1:
        return parts[0], None
    return parts[-1], " ".join(parts[:-1])


def _extract_contact_fields_from_text(text: str | None, fallback_email: str | None = None) -> dict[str, Any]:
    blob = (text or "").strip()
    if not blob:
        return {"sender_email": fallback_email}
    email_match = re.search(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", blob, flags=re.I)
    plz_city_match = re.search(r"\b(\d{4,5})\s+([A-Za-zÄÖÜäöüß\-\s]{2,})", blob)
    street_match = re.search(r"([A-Za-zÄÖÜäöüß\-\s]{3,})\s+(\d+[a-zA-Z]?)", blob)
    company_match = re.search(r"(gmbh|ug|ag|kg|ohg|e\.k\.|service|fotografie|bau|technik)", blob, flags=re.I)
    return {
        "sender_email": (email_match.group(0).strip() if email_match else fallback_email),
        "sender_street": (street_match.group(1).strip() if street_match else None),
        "sender_hausnr": (street_match.group(2).strip() if street_match else None),
        "sender_plz": (plz_city_match.group(1).strip() if plz_city_match else None),
        "sender_city": (plz_city_match.group(2).strip() if plz_city_match else None),
        "sender_company": (blob[:255] if company_match else None),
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


def _extract_recipient_hints(text: str | None) -> list[str]:
    blob = (text or "").strip()
    if not blob:
        return []
    hints: list[str] = []
    for match in re.finditer(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", blob, flags=re.I):
        value = str(match.group(0) or "").strip().lower()
        if value and value not in hints:
            hints.append(value)
    return hints[:10]


def _classify_message(subject: str | None, sender: str | None, attachment_names: list[str]) -> str:
    hay = " ".join([subject or "", sender or "", " ".join(attachment_names)]).lower()
    if any(k in hay for k in ("vertrag", "verträge", "contract", "rahmenvertrag")):
        return "contract"
    if any(k in hay for k in ("stundenzettel", "timesheet", "hours", "godziny")):
        if any(k in hay for k in ("kunde", "customer")):
            return "customer_timesheet"
        return "subcontractor_timesheet"
    if any(k in hay for k in ("rechnung", "invoice", "faktura")):
        if any(k in hay for k in ("subunternehmer", "su")):
            return "subcontractor_invoice"
        return "supplier_invoice"
    if any(k in hay for k in ("bestellung", "purchase order", "po-")):
        return "purchase_order"
    if any(k in hay for k in ("schein", "a1", "versicherung", "steuerbescheinigung")):
        return "other_proof"
    return "other"


def _entity_from_classification(classification: str) -> str:
    if classification in {"subcontractor_timesheet", "subcontractor_invoice"}:
        return "subunternehmer"
    if classification == "supplier_invoice":
        return "lieferant"
    if classification in {"customer_timesheet", "purchase_order"}:
        return "kunde"
    if classification == "contract":
        return "kunde"
    return "unknown"


def _quality_from_score(score: float | None) -> str | None:
    if score is None:
        return None
    if score >= 0.85:
        return "green"
    if score >= 0.55:
        return "yellow"
    return "red"


def _store_bytes(mailbox: str, message_id: str, file_name: str, data: bytes) -> str:
    root = Path(settings.documents_storage_root).parent / "raw" / "email"
    root.mkdir(parents=True, exist_ok=True)
    sub = root / _normalize(mailbox) / _normalize(message_id)
    sub.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^a-zA-Z0-9_.-]+", "_", file_name or "attachment.bin")
    target = sub / safe_name
    target.write_bytes(data)
    return str(target)


def _safe_storage_name(value: str | None, fallback: str) -> str:
    safe = re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(value or "").strip())
    return safe or fallback


def _committed_mail_attachment_path(item: MailStageItem, attachment: MailStageAttachment) -> Path:
    root = Path(settings.documents_storage_root).parent / "committed" / "documents"
    owner_kind = _normalize(item.entity_kind or "unknown") or "unknown"
    owner_ref = _normalize(item.prematch_entity_id or item.prematch_label or "unassigned") or "unassigned"
    doc_type = _normalize(_effective_doc_type_code(item.classification_type) or "other") or "other"
    year = str(datetime.now(UTC).year)
    target_dir = root / owner_kind / owner_ref / doc_type / year
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = _safe_storage_name(attachment.attachment_name, "attachment.bin")
    file_name = f"{attachment.file_hash[:12]}_{stem}"
    return target_dir / file_name


def _file_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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

        sha = _file_hash(payload)
        if sha in existing_hashes:
            skipped_duplicate += 1
            continue

        storage_path = _store_bytes(item.mailbox, item.message_id, meta.name, payload)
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

        db.add(
            MailStageAttachment(
                mail_stage_item_id=item.id,
                attachment_name=meta.name or "attachment.bin",
                mime_type=meta.content_type,
                size_bytes=meta.size,
                file_hash=sha,
                storage_path=storage_path,
                ocr_text=None,
                ocr_status="queued",
                text_is_empty=False,
                extracted_features=None,
                extracted_classification=None,
                existing_document_id=str(existing_doc) if existing_doc else None,
                is_duplicate=bool(existing_doc or duplicate_stage),
            )
        )
        existing_hashes.add(sha)
        downloaded += 1

    item.attachment_count = len(existing_hashes)
    item.has_attachments = item.attachment_count > 0
    if item.attachment_count == 0 and meta_rows:
        logger.warning(
            "mail-stage item has graph attachment metadata but no persisted files mailbox=%s message_id=%s",
            item.mailbox,
            item.message_id,
        )

    return {
        "listed": len(meta_rows),
        "stored": downloaded,
        "failed": failed,
        "skipped_inline": skipped_inline,
        "skipped_non_file": skipped_non_file,
        "skipped_duplicate": skipped_duplicate,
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


def _allowed_folder_scope(
    client: GraphMailClient,
    mailbox: str,
) -> tuple[list[str], dict[str, str]]:
    path_map = _folder_path_map(client, mailbox)
    allow_mode = (settings.ms_graph_mail_folder_scope_mode or "allowlist").strip().lower()
    allowed_names = {_normalize(name) for name in settings.ms_graph_mail_folder_allowlist_names}

    if allow_mode != "allowlist" or not allowed_names:
        ids = [folder_id for folder_id in path_map if folder_id]
        return ids, path_map

    allowed_ids: list[str] = []
    for folder_id, folder_path in path_map.items():
        if not folder_id:
            continue
        path_parts = [part for part in (folder_path or "").split("/") if part]
        normalized_parts = {_normalize(part) for part in path_parts}
        if normalized_parts.intersection(allowed_names):
            allowed_ids.append(folder_id)
    return allowed_ids, path_map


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


def _prematch_entity(
    db: Session,
    *,
    entity_kind: str,
    sender_email: str | None,
    subject: str | None,
    body_preview: str | None,
    attachment_names: list[str],
    signature_text: str | None,
    recipient_hints: list[str] | None = None,
) -> tuple[str | None, str | None, float | None, str | None, str]:
    tokens = [
        _normalize(sender_email),
        _normalize(subject),
        _normalize(body_preview),
        _normalize(" ".join(attachment_names)),
        _normalize(signature_text),
        _normalize(" ".join(recipient_hints or [])),
    ]
    token_blob = " ".join(t for t in tokens if t)

    if entity_kind == "subunternehmer":
        rows = db.execute(select(Contractor).where(Contractor.deleted_at.is_(None))).scalars().all()
        best = None
        score = 0.0
        for c in rows:
            keys = [_normalize(c.contractor_name), _normalize(c.contractor_first_name), _normalize(c.contractor_email)]
            local = 0.0
            for k in keys:
                if k and k in token_blob:
                    local += 0.35
            if local > score:
                best = c
                score = min(local, 0.99)
        if best and score >= 0.35:
            return str(best.id), f"{best.contractor_name} {best.contractor_first_name or ''}".strip(), score, "sql-name-email-token-match", "matched"
        return None, None, None, "no_subunternehmer_match", "unmatched"

    if entity_kind in {"kunde", "mandant"}:
        rows = db.execute(select(Customer).where(Customer.deleted_at.is_(None))).scalars().all()
        best = None
        score = 0.0
        for c in rows:
            keys = [_normalize(c.company_name), _normalize(c.company_name_normalized)]
            local = 0.0
            for k in keys:
                if k and k in token_blob:
                    local += 0.45
            if local > score:
                best = c
                score = min(local, 0.99)
        if best and score >= 0.45:
            return str(best.id), best.company_name, score, "sql-company-token-match", "matched"
        return None, None, None, "no_kunde_match", "unmatched"

    if entity_kind == "lieferant":
        rows = db.execute(select(Supplier).where(Supplier.deleted_at.is_(None))).scalars().all()
        best = None
        score = 0.0
        for s in rows:
            keys = [_normalize(s.name), _normalize(s.name_normalized), _normalize(s.email)]
            local = 0.0
            for k in keys:
                if k and k in token_blob:
                    local += 0.4
            if local > score:
                best = s
                score = min(local, 0.99)
        if best and score >= 0.4:
            return str(best.id), best.name, score, "sql-supplier-token-match", "matched"
        return None, None, None, "no_lieferant_match", "unmatched"

    return None, None, None, "entity_kind_unknown", "needs_review"


def preflight_mailbox(mailbox: str) -> dict[str, Any]:
    client = GraphMailClient()
    client.preflight(mailbox)
    return {"ok": True, "mailbox": mailbox, "detail": "Mailbox erreichbar und berechtigt"}


def create_stage_run(db: Session, *, mailbox: str, mode: str = "full") -> MailStageRun:
    run = MailStageRun(mailbox=mailbox, status="queued", mode=mode)
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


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
        run.status = "cancelled"
        run.finished_at = datetime.now(UTC)
        run.last_error = reason
        cancelled.append(str(run.id))
    if cancelled:
        db.commit()
    return {
        "ok": True,
        "stale_only": stale_only,
        "running_before": len(rows),
        "cancelled": len(cancelled),
        "cancelled_run_ids": cancelled,
    }


def build_run_progress(db: Session, *, run_id: UUID) -> dict[str, Any]:
    run = get_stage_run(db, run_id)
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
    phase_reason = None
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
    return {
        "run_id": run.id,
        "mailbox": run.mailbox,
        "status": run.status,
        "current_phase": current_phase,
        "phase_reason": phase_reason,
        "last_progress_at": run.updated_at,
        "is_stale": is_stale,
        "stale_for_seconds": stale_for_seconds,
        "phases": phases,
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


def run_stage_ingestion_full(db: Session, *, run_id: UUID, top: int = 100) -> MailStageRun:
    run = get_stage_run(db, run_id)
    if run.status in {"done", "cancelled"}:
        return run
    run.status = "running"
    run.started_at = run.started_at or datetime.now(UTC)
    db.commit()

    client = GraphMailClient()
    mailbox_state = get_or_create_mailbox_state(db, mailbox=run.mailbox)
    mailbox_state.last_run_started_at = datetime.now(UTC)
    mailbox_state.last_run_status = "running"
    db.commit()

    delta_since = None
    if run.mode in {"delta", "cron"}:
        delta_since = _parse_received(mailbox_state.last_seen_received_at)

    allowed_folder_ids, folder_paths = _allowed_folder_scope(client, run.mailbox)
    if not allowed_folder_ids:
        run.status = "failed"
        run.last_error = "No folders matched configured allowlist scope"
        run.finished_at = datetime.now(UTC)
        db.commit()
        db.refresh(run)
        return run
    run.total_folders = len(allowed_folder_ids)
    db.commit()

    try:
        start_idx = 0
        if run.current_folder_id and run.current_folder_id in allowed_folder_ids:
            start_idx = allowed_folder_ids.index(run.current_folder_id)

        for idx in range(start_idx, len(allowed_folder_ids)):
            run = get_stage_run(db, run_id)
            if run.status in {"paused", "cancelled"}:
                return run

            folder_id = allowed_folder_ids[idx]
            folder_path = folder_paths.get(folder_id) or folder_id
            run.current_folder_id = folder_id
            run.current_folder_name = folder_path.split("/")[-1] if folder_path else folder_id
            db.commit()

            next_link = run.next_link if run.current_folder_id == folder_id else None
            while True:
                run = get_stage_run(db, run_id)
                if run.status in {"paused", "cancelled"}:
                    return run

                page = client.list_folder_messages_page(
                    run.mailbox,
                    folder_id=folder_id,
                    top=top,
                    next_link=next_link,
                )
                if not page.messages and not next_link:
                    break

                for msg in page.messages:
                    msg_received_dt = _parse_received(msg.received_at)
                    if delta_since and msg_received_dt and msg_received_dt <= delta_since:
                        continue
                    run.total_messages_seen += 1
                    if msg.received_at:
                        run.last_message_received_at = msg.received_at
                    if not msg.has_attachments:
                        continue
                    run.total_messages_with_attachments += 1

                    try:
                        existing = db.execute(
                            select(MailStageItem)
                            .where(
                                MailStageItem.mailbox == run.mailbox,
                                MailStageItem.message_id == msg.id,
                                MailStageItem.deleted_at.is_(None),
                            )
                            .order_by(MailStageItem.created_at.desc())
                            .limit(1)
                        ).scalar_one_or_none()
                        raw_attachment_meta = client.list_attachments(run.mailbox, msg.id)
                        non_inline_attachment_meta = [a for a in raw_attachment_meta if not a.is_inline]
                        if existing:
                            existing.run_id = run.id
                            existing.source_folder_id = folder_id
                            existing.source_folder_path = folder_path
                            existing.source_folder_name = folder_path.split("/")[-1] if folder_path else folder_id
                            existing.graph_parent_folder_id = msg.parent_folder_id or folder_id
                            existing.subject = msg.subject
                            existing.sender_name = msg.sender_name
                            existing.sender_email = msg.sender_email
                            existing.received_at = msg.received_at
                            existing.sent_at = msg.sent_at
                            existing.body_preview = msg.body_preview
                            existing.signature_text = _extract_signature(msg.body_preview)
                            if _attachment_row_count(db, item_id=existing.id) == 0 and non_inline_attachment_meta:
                                repair_stats = _ingest_stage_item_attachments(
                                    db,
                                    client=client,
                                    item=existing,
                                    attachment_meta=raw_attachment_meta,
                                )
                                run.total_failed += int(repair_stats["failed"])
                            else:
                                persisted_count = _attachment_row_count(db, item_id=existing.id)
                                existing.attachment_count = persisted_count
                                existing.has_attachments = persisted_count > 0
                            if run.mode == "full" and existing.processing_state == "staged":
                                attachment_names = [a.name for a in non_inline_attachment_meta if a.name]
                                classification = _classify_message(msg.subject, msg.sender_email, attachment_names)
                                existing.classification_type = classification
                                existing.entity_kind = _entity_from_classification(classification)
                                recipient_hints = _extract_recipient_hints(msg.body_preview)
                                (
                                    existing.prematch_entity_id,
                                    existing.prematch_label,
                                    existing.prematch_confidence,
                                    existing.prematch_reason,
                                    existing.matching_status,
                                ) = _prematch_entity(
                                    db,
                                    entity_kind=existing.entity_kind,
                                    sender_email=msg.sender_email,
                                    subject=msg.subject,
                                    body_preview=msg.body_preview,
                                    attachment_names=attachment_names,
                                    signature_text=existing.signature_text,
                                    recipient_hints=recipient_hints,
                                )
                                existing_attachments = list_stage_attachments(db, existing.id)
                                for att in existing_attachments:
                                    _analyze_attachment(db, item=existing, att=att, force=True)
                                _recompute_item_matching(db, existing)
                            run.total_already_present += 1
                            continue

                        attachment_names = [a.name for a in non_inline_attachment_meta if a.name]
                        classification = _classify_message(msg.subject, msg.sender_email, attachment_names)
                        entity_kind = _entity_from_classification(classification)
                        signature = _extract_signature(msg.body_preview)
                        recipient_hints = _extract_recipient_hints(msg.body_preview)
                        prematch_entity_id, prematch_label, prematch_confidence, prematch_reason, matching_status = _prematch_entity(
                            db,
                            entity_kind=entity_kind,
                            sender_email=msg.sender_email,
                            subject=msg.subject,
                            body_preview=msg.body_preview,
                            attachment_names=attachment_names,
                            signature_text=signature,
                            recipient_hints=recipient_hints,
                        )

                        item = MailStageItem(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            internet_message_id=msg.internet_message_id,
                            source_folder_id=folder_id,
                            source_folder_name=folder_path.split("/")[-1] if folder_path else folder_id,
                            source_folder_path=folder_path,
                            graph_parent_folder_id=msg.parent_folder_id or folder_id,
                            subject=msg.subject,
                            sender_name=msg.sender_name,
                            sender_email=msg.sender_email,
                            received_at=msg.received_at,
                            sent_at=msg.sent_at,
                            body_preview=msg.body_preview,
                            signature_text=signature,
                            classification_type=classification,
                            entity_kind=entity_kind,
                            prematch_entity_id=prematch_entity_id,
                            prematch_label=prematch_label,
                            prematch_confidence=prematch_confidence,
                            prematch_reason=prematch_reason,
                            matching_status=matching_status,
                            matching_score=prematch_confidence,
                            matching_quality=_quality_from_score(prematch_confidence),
                            matching_reasons={"initial_prematch_reason": prematch_reason},
                            has_attachments=False,
                            attachment_count=0,
                            processing_state="staged",
                        )
                        db.add(item)
                        db.flush()

                        ingest_stats = _ingest_stage_item_attachments(
                            db,
                            client=client,
                            item=item,
                            attachment_meta=raw_attachment_meta,
                        )
                        run.total_failed += int(ingest_stats["failed"])

                        run.total_inserted += 1
                    except IntegrityError:
                        db.rollback()
                        run = get_stage_run(db, run_id)
                        run.total_already_present += 1
                        db.commit()
                    except Exception as exc:  # noqa: BLE001
                        db.rollback()
                        run = get_stage_run(db, run_id)
                        run.total_failed += 1
                        run.last_error = str(exc)[:2000]
                        db.commit()
                    else:
                        db.commit()

                next_link = page.next_link
                run.next_link = next_link
                db.commit()
                if next_link:
                    continue
                break

            run.next_link = None
            run.processed_folders = max(run.processed_folders, idx + 1)
            db.commit()

        run.status = "done"
        run.finished_at = datetime.now(UTC)
        run.next_link = None
        if run.last_message_received_at:
            mailbox_state = get_or_create_mailbox_state(db, mailbox=run.mailbox)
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
        return run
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
    limit: int = 200,
    offset: int = 0,
) -> list[MailStageItem]:
    stmt = select(MailStageItem).where(MailStageItem.deleted_at.is_(None))
    if not include_processed:
        stmt = stmt.where(MailStageItem.processing_state == "staged")
    if (settings.ms_graph_mail_folder_scope_mode or "allowlist").strip().lower() == "allowlist":
        allow_names = [name.strip() for name in settings.ms_graph_mail_folder_allowlist_names if name.strip()]
        if allow_names:
            stmt = stmt.where(
                or_(*[MailStageItem.source_folder_name.ilike(name) for name in allow_names])
            )
    if classification_type:
        normalized = _effective_doc_type_code(classification_type)
        aliases = _classification_aliases(normalized)
        stmt = stmt.where(MailStageItem.classification_type.in_(aliases))
    if entity_kind:
        stmt = stmt.where(MailStageItem.entity_kind == entity_kind)
    if matching_status:
        stmt = stmt.where(MailStageItem.matching_status == matching_status)
    if source_folder_id:
        stmt = stmt.where(MailStageItem.source_folder_id == source_folder_id)
    if run_id:
        stmt = stmt.where(MailStageItem.run_id == run_id)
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
    stmt = stmt.order_by(MailStageItem.created_at.desc()).offset(max(0, offset)).limit(max(1, min(limit, 1000)))
    rows = db.execute(stmt).scalars().all()
    item_ids = [row.id for row in rows]
    attachment_rows: list[tuple[UUID, str]] = []
    if item_ids:
        attachment_rows = db.execute(
            select(MailStageAttachment.mail_stage_item_id, MailStageAttachment.ocr_status).where(
                MailStageAttachment.mail_stage_item_id.in_(item_ids),
                MailStageAttachment.deleted_at.is_(None),
            )
        ).all()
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
    type_rows = db.execute(
        select(DocumentType).where(
            DocumentType.code.in_(codes),
            DocumentType.deleted_at.is_(None),
        )
    ).scalars().all()
    label_by_code = {str(r.code): r.label_de for r in type_rows}
    for row in rows:
        code = _effective_doc_type_code(row.classification_type)
        row.classification_label_de = label_by_code.get(code) or code
        status, label = _storage_concept_status(code)
        row.storage_concept_status = status
        row.storage_concept_label = label
        att_statuses = attachment_status_by_item.get(row.id, [])
        attachments_total = len(att_statuses)
        attachments_done = sum(1 for s in att_statuses if s == "done")
        attachments_failed = sum(1 for s in att_statuses if s == "failed")
        latest_event = latest_events_by_item.get(row.id)
        run_state = run_status_by_id.get(row.run_id) if row.run_id else None
        check_hits = 0
        total_checks = len(MATCHING_CHECK_KEYS)
        reasons_list = []
        if isinstance(row.matching_reasons, dict):
            maybe_reasons = row.matching_reasons.get("reasons")
            if isinstance(maybe_reasons, list):
                reasons_list = [str(x or "") for x in maybe_reasons]
        for check_key in MATCHING_CHECK_KEYS:
            if any(reason.startswith(check_key) for reason in reasons_list):
                check_hits += 1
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
                "status": "done" if row.attachment_count > 0 else "pending",
                "detail": f"{int(row.attachment_count or 0)} Anhänge",
            },
            {
                "stage": "OCR",
                "status": (
                    "done"
                    if attachments_total > 0 and attachments_done == attachments_total
                    else ("failed" if attachments_failed > 0 else "processing")
                ),
                "detail": f"done={attachments_done} failed={attachments_failed} total={attachments_total}",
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
    return rows


def update_stage_item(db: Session, *, item_id: UUID, patch: dict[str, Any]) -> MailStageItem:
    item = db.get(MailStageItem, item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")

    if patch.get("classification_type") is not None:
        v = str(patch["classification_type"]).strip()
        exists = db.execute(
            select(DocumentType.id)
            .where(
                DocumentType.code == v,
                DocumentType.deleted_at.is_(None),
            )
            .order_by(DocumentType.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if not exists:
            raise ValueError("Unsupported classification_type (must be document_types.code)")
        item.classification_type = v
    if patch.get("entity_kind") is not None:
        v = str(patch["entity_kind"]).strip()
        if v not in ENTITY_KINDS:
            raise ValueError("Unsupported entity_kind")
        item.entity_kind = v
    if patch.get("prematch_entity_id") is not None:
        item.prematch_entity_id = str(patch["prematch_entity_id"]).strip() or None
    if patch.get("prematch_label") is not None:
        item.prematch_label = str(patch["prematch_label"]).strip() or None
    if patch.get("prematch_confidence") is not None:
        item.prematch_confidence = float(patch["prematch_confidence"])
    if patch.get("prematch_reason") is not None:
        item.prematch_reason = str(patch["prematch_reason"]).strip() or None
    if patch.get("matching_status") is not None:
        v = str(patch["matching_status"]).strip()
        if v not in MATCHING_STATUSES:
            raise ValueError("Unsupported matching_status")
        item.matching_status = v

    db.commit()
    db.refresh(item)
    return item


def list_stage_attachments(db: Session, item_id: UUID) -> list[MailStageAttachment]:
    return db.execute(
        select(MailStageAttachment)
        .where(
            MailStageAttachment.mail_stage_item_id == item_id,
            MailStageAttachment.deleted_at.is_(None),
        )
        .order_by(MailStageAttachment.created_at.desc())
    ).scalars().all()


def _extract_attachment_features(*, attachment_name: str | None, ocr_text: str | None) -> dict[str, Any]:
    text = (ocr_text or "").strip()
    name = (attachment_name or "").strip()
    text_low = text.lower()
    name_low = name.lower()
    invoice_no = None
    invoice_match = re.search(r"(?:invoice|rechnung|faktura)[^\w]?[\s#:.-]*([a-z0-9\/-]{4,})", text_low, flags=re.I)
    if invoice_match:
        invoice_no = invoice_match.group(1)
    amount = None
    amount_match = re.search(r"(\d{1,3}(?:[.,]\d{3})*[.,]\d{2})\s?(?:eur|€)", text_low)
    if amount_match:
        amount = amount_match.group(1)
    supplier_hint = any(token in f"{name_low} {text_low}" for token in ("microsoft", "hosting", "lizenz", "license"))
    sub_hint = any(token in f"{name_low} {text_low}" for token in ("subunternehmer", "stundenzettel", "a1", "godziny"))
    if any(token in f"{name_low} {text_low}" for token in ("vertrag", "contract", "rahmenvertrag")):
        cls = "contract"
    elif "mahnung" in text_low or "zahlungserinnerung" in text_low:
        cls = "other_proof"
    elif any(token in f"{name_low} {text_low}" for token in ("rechnung", "invoice", "faktura")):
        cls = "subcontractor_invoice" if sub_hint else "supplier_invoice"
    elif any(token in f"{name_low} {text_low}" for token in ("stundenzettel", "timesheet", "godziny")):
        cls = "subcontractor_timesheet"
    else:
        cls = "other"
    return {
        "invoice_no": invoice_no,
        "amount_hint": amount,
        "supplier_hint": supplier_hint,
        "subunternehmer_hint": sub_hint,
        "text_length": len(text),
        "classification_hint": cls,
    }


def _attachment_analysis_payload(att: MailStageAttachment) -> dict[str, Any]:
    features = att.extracted_features or {}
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
        "classification_hint": att.extracted_classification,
        "confidence": float(features.get("classification_confidence") or (0.99 if att.existing_document_id else 0.35)),
        "reasons": reasons,
        "flags": list(features.get("analysis_flags") or []),
    }


def _mark_attachment_broken(att: MailStageAttachment, *, reason: str) -> None:
    att.ocr_status = "failed"
    features = att.extracted_features or {}
    flags = list(features.get("analysis_flags") or [])
    if reason not in flags:
        flags.append(reason)
    features["analysis_flags"] = flags[-20:]
    att.extracted_features = features


def _repair_missing_attachment_file(*, item: MailStageItem, att: MailStageAttachment) -> bool:
    try:
        current = Path(att.storage_path)
        if current.exists():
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


def _analyze_attachment(db: Session, *, item: MailStageItem, att: MailStageAttachment, force: bool = False) -> dict[str, Any]:
    needs_processing = force or att.ocr_status in {"queued", "failed"} or att.text_is_empty or not (att.ocr_text or "").strip()
    if not needs_processing and att.ocr_status == "done":
        return _attachment_analysis_payload(att)

    att.ocr_status = "processing"
    db.flush()

    flags: list[str] = []
    extracted_text: str | None = None
    translation_text_de: str | None = None
    try:
        source_path = Path(att.storage_path)
        if not source_path.exists():
            repaired = _repair_missing_attachment_file(item=item, att=att)
            db.flush()
            if not repaired:
                _mark_attachment_broken(att, reason="file_missing_broken")
                db.flush()
                raise FileNotFoundError("attachment_file_missing")
        payload = Path(att.storage_path).read_bytes()
        name_low = (att.attachment_name or "").lower()
        mime_low = (att.mime_type or "").lower()
        if name_low.endswith(".pdf") or "pdf" in mime_low:
            extracted_text = (extract_text_from_pdf_bytes(payload) or "")[:20000]
        elif name_low.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")) or mime_low.startswith("image/"):
            flags.append("image_ocr_not_configured")
        elif name_low.endswith((".xls", ".xlsx")):
            flags.append("xls_preview_requires_secure_download")
        else:
            flags.append("binary_preview_only")

        if extracted_text and extracted_text.strip():
            translation_text_de = translate_to_german(extracted_text)
        text_is_empty = len((extracted_text or "").strip()) < 20
        features = _extract_attachment_features(attachment_name=att.attachment_name, ocr_text=extracted_text)
        features["translation_text_de"] = translation_text_de
        features["classification_confidence"] = 0.99 if att.existing_document_id else (0.72 if features.get("classification_hint") else 0.35)
        features["analysis_flags"] = flags + (["text_empty"] if text_is_empty else [])

        att.ocr_text = extracted_text or None
        att.text_is_empty = text_is_empty
        att.extracted_features = features
        att.extracted_classification = features.get("classification_hint")
        att.ocr_status = "done"
        _recompute_item_matching(db, item)
        db.flush()
        return _attachment_analysis_payload(att)
    except Exception as exc:  # noqa: BLE001
        _mark_attachment_broken(att, reason=f"analyze_failed:{str(exc)[:120]}")
        db.flush()
        raise


def analyze_stage_attachment(db: Session, *, attachment_id: UUID, force: bool = False) -> dict[str, Any]:
    att = db.get(MailStageAttachment, attachment_id)
    if not att or att.deleted_at is not None:
        raise ValueError("Attachment not found")
    item = db.get(MailStageItem, att.mail_stage_item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")
    payload = _analyze_attachment(db, item=item, att=att, force=force)
    db.commit()
    return payload


def run_bulk_reclassification(
    db: Session,
    *,
    limit: int = 300,
    only_staged: bool = True,
    full_scan: bool = True,
) -> dict[str, Any]:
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
    for att, item in rows:
        try:
            _analyze_attachment(db, item=item, att=att, force=full_scan)
            processed += 1
        except Exception:
            failed += 1
            failed_attachment_ids.append(str(att.id))
    if full_scan:
        touched_item_ids = {item.id for _, item in rows}
        for item_id in touched_item_ids:
            item = db.get(MailStageItem, item_id)
            if item is None or item.deleted_at is not None:
                continue
            _recompute_item_matching(db, item)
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
    return {
        "ok": True,
        "processed": processed,
        "failed": failed,
        "remaining": remaining,
        "failed_attachment_ids": failed_attachment_ids[:100],
    }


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
                repaired = _repair_missing_attachment_file(item=item, att=att)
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
    if item.body_preview:
        parts.append(str(item.body_preview).strip())
    if item.signature_text:
        parts.append(str(item.signature_text).strip())
    attachment_texts = [str(a.ocr_text).strip() for a in attachments if a.ocr_text and str(a.ocr_text).strip()]
    if attachment_texts:
        parts.append("\n\n--- attachment OCR/text ---\n\n".join(attachment_texts))
    merged = "\n\n".join([p for p in parts if p])
    return merged or None


def _build_takeover_suggestion(item: MailStageItem, attachments: list[MailStageAttachment]) -> dict[str, Any]:
    message_text = _build_message_text(item, attachments) or ""
    contact = _extract_contact_fields_from_text(message_text, fallback_email=item.sender_email)
    sender_name = (item.sender_name or "").strip() or (item.prematch_label or "").strip() or None
    last_name, first_name = _split_person_name(sender_name)
    amount_hint = None
    invoice_no_hint = None
    for att in attachments:
        features = att.extracted_features or {}
        if not amount_hint and features.get("amount_hint"):
            amount_hint = features.get("amount_hint")
        if not invoice_no_hint and features.get("invoice_no"):
            invoice_no_hint = features.get("invoice_no")
    return {
        "sender_name": sender_name,
        "sender_firstname": first_name,
        "sender_company": contact.get("sender_company"),
        "sender_street": contact.get("sender_street"),
        "sender_hausnr": contact.get("sender_hausnr"),
        "sender_plz": contact.get("sender_plz"),
        "sender_city": contact.get("sender_city"),
        "sender_country": "Deutschland",
        "sender_email": contact.get("sender_email"),
        "invoice_nr": invoice_no_hint,
        "value_euro": amount_hint,
    }


def _upsert_documents_email_projection(
    db: Session,
    *,
    item: MailStageItem,
    storage: MailStorage,
    attachments: list[MailStageAttachment],
) -> None:
    folder_path = (item.source_folder_path or item.source_folder_name or storage.message_folder or "Inbox").strip() or "Inbox"
    folder_id = (
        (item.source_folder_id or item.graph_parent_folder_id or "").strip()
        or f"legacy:{hashlib.md5(f'{item.mailbox}:{folder_path}'.encode('utf-8')).hexdigest()}"
    )
    message_date = _parse_dt(item.received_at) or _parse_dt(item.sent_at) or item.committed_at or datetime.now(UTC)
    direction = "sent" if (item.sender_email or "").strip().lower() == (item.mailbox or "").strip().lower() else "received"
    thread_key = _derive_thread_key(
        conversation_id=None,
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
    row.thread_key = thread_key
    row.folder_id_o365 = folder_id
    row.folder_path = folder_path
    row.direction = direction
    row.sender_email = item.sender_email
    row.sender_name = item.sender_name
    row.subject = item.subject
    row.subject_normalized = (item.subject or "").strip().lower() or None
    row.body_text = _build_message_text(item, attachments)
    row.message_date = message_date
    row.received_at = _parse_dt(item.received_at)
    row.sent_at = _parse_dt(item.sent_at)
    row.has_attachments = bool(attachments)
    row.classification_type = item.classification_type
    row.entity_kind = item.entity_kind
    row.matching_score = item.matching_score
    row.processing_state = "committed"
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
    row.source_storage_id = storage.id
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
        db.add(
            DocumentsEmailAttachment(
                email_id=row.id,
                attachment_name=att.attachment_name,
                mime_type=att.mime_type,
                size_bytes=att.size_bytes,
                file_hash=att.file_hash,
                document_id=document_id,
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


def _persist_stage_item_to_storage(db: Session, *, item: MailStageItem) -> MailStorage:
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
    _upsert_documents_email_projection(db, item=item, storage=storage, attachments=attachments)
    _sync_invoice_documents_from_stage_item(db, item=item, attachments=attachments)
    return storage


def _resolve_document_type_id(db: Session, code: str) -> UUID | None:
    row = db.execute(
        select(DocumentType.id)
        .where(DocumentType.code == code, DocumentType.deleted_at.is_(None))
        .order_by(DocumentType.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    return row


def _sync_invoice_documents_from_stage_item(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
) -> None:
    effective_code = _effective_doc_type_code(item.classification_type)
    if effective_code not in INVOICE_CLASSIFICATIONS:
        return
    doc_type_code = CLASSIFICATION_TO_DOC_TYPE.get(item.classification_type) or effective_code
    if not doc_type_code:
        return
    doc_type_id = _resolve_document_type_id(db, doc_type_code)
    if not doc_type_id:
        return
    suggestion = _build_takeover_suggestion(item, attachments)
    for att in attachments:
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
            file_path = Path(att.storage_path)
            if not file_path.exists():
                continue
            existing_doc = Document(
                document_type_id=doc_type_id,
                file_path=str(file_path),
                original_filename=att.attachment_name,
                mime_type=att.mime_type or "application/octet-stream",
                size_bytes=att.size_bytes,
                source=DocumentSource.email.value,
                owner_kind=OwnerKind.supplier.value if item.entity_kind == "lieferant" else OwnerKind.contractor.value,
                owner_id=UUID(item.prematch_entity_id) if item.prematch_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", item.prematch_entity_id) else None,
                reference_no=suggestion.get("invoice_nr"),
                content_hash=att.file_hash,
                ocr_text=att.ocr_text,
                review_status=ReviewStatus.classified.value,
                status=DocumentStatus.assigned.value,
                notes=f"mail_stage_item={item.id}",
            )
            db.add(existing_doc)
            db.flush()
        default_payload = {
            "sender_type": "lieferant" if item.entity_kind == "lieferant" else "subunternehmer",
            "invoice_type": "incoming",
            "paid_status": "open",
            "invoice_nr": suggestion.get("invoice_nr"),
            "value_euro": suggestion.get("value_euro"),
            "sender_name": suggestion.get("sender_name"),
            "sender_firstname": suggestion.get("sender_firstname"),
            "sender_company": suggestion.get("sender_company"),
            "sender_street": suggestion.get("sender_street"),
            "sender_hausnr": suggestion.get("sender_hausnr"),
            "sender_plz": suggestion.get("sender_plz"),
            "sender_city": suggestion.get("sender_city"),
            "sender_country": suggestion.get("sender_country"),
            "sender_email": suggestion.get("sender_email"),
        }
        document_invoices.upsert_invoice_by_document_id(
            db,
            document_id=existing_doc.id,
            payload=default_payload,
            source_stage_item_id=item.id,
        )


def _recompute_item_matching(db: Session, item: MailStageItem) -> None:
    attachments = list_stage_attachments(db, item.id)
    confidence = item.prematch_confidence or 0.0
    reasons: list[str] = []
    priority_hits: list[str] = []

    # Priority 1: exact document/hash match.
    hash_matches = sum(1 for a in attachments if a.existing_document_id)
    if hash_matches:
        confidence = max(confidence, 0.99)
        reasons.append("p1_exact_file_hash_match")
        priority_hits.append("document_hash")

    # Priority 2: OCR/feature-based document class.
    feature_classes = [a.extracted_classification for a in attachments if a.extracted_classification]
    if feature_classes:
        best_class = max(set(feature_classes), key=feature_classes.count)
        normalized_best_class = _effective_doc_type_code(best_class)
        current_code = _effective_doc_type_code(item.classification_type)
        if current_code in {"other", "subcontractor_invoice", "supplier_invoice"}:
            item.classification_type = normalized_best_class
        confidence = max(confidence, 0.9)
        reasons.append(f"p2_ocr_doc_classification:{normalized_best_class}")
        priority_hits.append("ocr_doc_classification")

    # Priority 3: entity/name/email matching.
    attachment_ocr_blob = " ".join(
        (str(a.ocr_text or "")[:2000]).lower() for a in attachments if a.ocr_text
    )
    token_blob = _normalize(
        " ".join(
            [
                str(item.sender_email or ""),
                str(item.sender_name or ""),
                str(item.subject or ""),
                str(item.body_preview or ""),
                str(item.signature_text or ""),
                attachment_ocr_blob,
            ]
        )
    )

    if item.sender_email:
        sender_low = item.sender_email.strip().lower()
        contractor_hit = db.execute(
            select(Contractor.id)
            .where(Contractor.contractor_email.ilike(sender_low), Contractor.deleted_at.is_(None))
            .order_by(Contractor.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        supplier_hit = db.execute(
            select(Supplier.id)
            .where(Supplier.email.ilike(sender_low), Supplier.deleted_at.is_(None))
            .order_by(Supplier.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if contractor_hit:
            confidence = max(confidence, 0.82)
            item.entity_kind = "subunternehmer"
            item.prematch_entity_id = str(contractor_hit)
            reasons.append("p3_sender_email_matches_subunternehmer")
            priority_hits.append("entity_signal")
        if supplier_hit:
            confidence = max(confidence, 0.82)
            item.entity_kind = "lieferant"
            item.prematch_entity_id = str(supplier_hit)
            reasons.append("p3_sender_email_matches_lieferant")
            priority_hits.append("entity_signal")

    if token_blob:
        supplier_rows = db.execute(select(Supplier).where(Supplier.deleted_at.is_(None))).scalars().all()
        contractor_rows = db.execute(select(Contractor).where(Contractor.deleted_at.is_(None))).scalars().all()
        customer_rows = db.execute(select(Customer).where(Customer.deleted_at.is_(None))).scalars().all()
        customer_contact_rows = db.execute(
            select(CustomerContact).where(CustomerContact.deleted_at.is_(None))
        ).scalars().all()
        for s in supplier_rows:
            for key in (_normalize(s.name), _normalize(s.name_normalized), _normalize(s.email)):
                if key and key in token_blob:
                    confidence = max(confidence, 0.82)
                    item.entity_kind = "lieferant"
                    item.prematch_entity_id = str(s.id)
                    item.prematch_label = s.name
                    reasons.append("p3_token_match_supplier")
                    priority_hits.append("entity_signal")
                    break
        for c in contractor_rows:
            for key in (_normalize(c.contractor_name), _normalize(c.contractor_first_name), _normalize(c.contractor_email)):
                if key and key in token_blob:
                    confidence = max(confidence, 0.8)
                    item.entity_kind = "subunternehmer"
                    item.prematch_entity_id = str(c.id)
                    item.prematch_label = f"{c.contractor_name} {c.contractor_first_name or ''}".strip()
                    reasons.append("p3_token_match_subunternehmer")
                    priority_hits.append("entity_signal")
                    break
        for c in customer_rows:
            for key in (_normalize(c.company_name), _normalize(c.company_name_normalized)):
                if key and key in token_blob:
                    confidence = max(confidence, 0.78)
                    item.entity_kind = "kunde"
                    item.prematch_entity_id = str(c.id)
                    item.prematch_label = c.company_name
                    reasons.append("p3_token_match_kunde")
                    priority_hits.append("entity_signal")
                    break
        for cc in customer_contact_rows:
            for key in (_normalize(cc.email), _normalize(cc.last_name), _normalize(cc.first_name)):
                if key and key in token_blob and cc.customer_id:
                    confidence = max(confidence, 0.79)
                    item.entity_kind = "kunde"
                    item.prematch_entity_id = str(cc.customer_id)
                    item.prematch_label = f"{cc.last_name}, {cc.first_name or ''}".strip(", ")
                    reasons.append("p3_token_match_kundenkontakt")
                    priority_hits.append("entity_signal")
                    break

    item.matching_score = round(min(max(confidence, 0.0), 0.99), 3)
    item.matching_quality = _quality_from_score(item.matching_score)
    item.matching_reasons = {
        "priority_order": ["document_hash", "ocr_doc_classification", "entity_signal"],
        "priority_hits": priority_hits,
        "hash_match_count": hash_matches,
        "reasons": reasons,
    }

    if item.matching_score >= 0.85:
        item.matching_status = "matched"
    elif item.matching_score >= 0.55:
        item.matching_status = "needs_review"
    else:
        item.matching_status = "unmatched"


def process_pending_attachment_enrichment(
    db: Session,
    *,
    mailbox: str | None = None,
    limit: int = 200,
) -> dict[str, Any]:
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

    rows = db.execute(stmt).all()
    processed = 0
    failed = 0
    for att, item in rows:
        try:
            _analyze_attachment(db, item=item, att=att, force=False)
            processed += 1
        except Exception:
            att.ocr_status = "failed"
            failed += 1
        db.commit()

    remaining = (
        db.execute(
            select(func.count(MailStageAttachment.id)).where(
                MailStageAttachment.deleted_at.is_(None),
                MailStageAttachment.ocr_status.in_(["queued", "failed"]),
            )
        ).scalar_one()
        or 0
    )
    return {"processed": processed, "failed": failed, "remaining": int(remaining)}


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


def _score_hits(token_blob: str, candidates: list[tuple[str, str, str]]) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for entity_id, label, key_blob in candidates:
        score = 0.0
        reasons: list[str] = []
        for key in [k for k in key_blob.split(" ") if k]:
            if key and key in token_blob:
                score += 0.35
                reasons.append(f"token:{key[:32]}")
        if score <= 0:
            continue
        hits.append(
            {
                "entity_id": entity_id,
                "label": label,
                "confidence": min(score, 0.99),
                "reason": ", ".join(reasons[:4]) or "token-match",
            }
        )
    hits.sort(key=lambda x: x["confidence"], reverse=True)
    return hits[:8]


def build_stage_item_research(db: Session, *, item_id: UUID) -> dict[str, Any]:
    item = db.get(MailStageItem, item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")

    attachments = list_stage_attachments(db, item.id)
    token_blob = " ".join(
        [
            _normalize(item.sender_email),
            _normalize(item.sender_name),
            _normalize(item.subject),
            _normalize(item.body_preview),
        ]
    )
    token_blob = token_blob.strip()

    contractor_candidates = [
        (
            str(c.id),
            f"{c.contractor_name} {c.contractor_first_name or ''}".strip(),
            " ".join([_normalize(c.contractor_name), _normalize(c.contractor_first_name), _normalize(c.contractor_email)]),
        )
        for c in db.execute(select(Contractor).where(Contractor.deleted_at.is_(None))).scalars().all()
    ]
    customer_candidates = [
        (
            str(c.id),
            c.company_name,
            " ".join([_normalize(c.company_name), _normalize(c.company_name_normalized)]),
        )
        for c in db.execute(select(Customer).where(Customer.deleted_at.is_(None))).scalars().all()
    ]
    contact_candidates = [
        (
            str(cc.id),
            f"{cc.last_name}, {cc.first_name or ''}".strip(", "),
            " ".join([_normalize(cc.first_name), _normalize(cc.last_name), _normalize(cc.email), _normalize(cc.position)]),
        )
        for cc in db.execute(select(CustomerContact).where(CustomerContact.deleted_at.is_(None))).scalars().all()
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
    for att in attachments:
        doc_id = db.execute(
            select(Document.id)
            .where(
                Document.content_hash == att.file_hash,
                Document.deleted_at.is_(None),
            )
            .order_by(Document.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        hash_hits.append(
            {
                "attachment_id": str(att.id),
                "attachment_name": att.attachment_name,
                "file_hash": att.file_hash,
                "existing_document_id": str(doc_id) if doc_id else att.existing_document_id,
                "confidence": 0.99 if doc_id else 0.0,
                "reason": "exact_file_hash_match" if doc_id else "no_hash_match",
            }
        )

    takeover_suggestion = _build_takeover_suggestion(item, attachments)
    invoice_candidate = {
        "invoice_nr": takeover_suggestion.get("invoice_nr"),
        "value_euro": takeover_suggestion.get("value_euro"),
        "sender_email": takeover_suggestion.get("sender_email"),
        "sender_company": takeover_suggestion.get("sender_company"),
    }

    return {
        "item_id": str(item.id),
        "best": {
            "subunternehmer": _score_hits(token_blob, contractor_candidates)[:3],
            "kunde": _score_hits(token_blob, customer_candidates)[:3],
            "kundenkontakt": _score_hits(token_blob, contact_candidates)[:3],
            "lieferant": _score_hits(token_blob, supplier_candidates)[:3],
            "documents_by_hash": [h for h in hash_hits if h["existing_document_id"]],
        },
        "alternatives": {
            "subunternehmer": _score_hits(token_blob, contractor_candidates)[3:8],
            "kunde": _score_hits(token_blob, customer_candidates)[3:8],
            "kundenkontakt": _score_hits(token_blob, contact_candidates)[3:8],
            "lieferant": _score_hits(token_blob, supplier_candidates)[3:8],
            "documents_by_hash": [h for h in hash_hits if not h["existing_document_id"]],
        },
        "takeover_suggestion": takeover_suggestion,
        "invoice_candidate": invoice_candidate,
    }


def _normalize_company_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _normalize(value)).strip("_")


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
            contractor_email=str(data.get("contractor_email") or item.sender_email or "").strip() or None,
            contractor_phone=str(data.get("contractor_phone") or "").strip() or None,
            contractor_street=str(data.get("contractor_street") or "").strip() or None,
            contractor_house_number=str(data.get("contractor_house_number") or "").strip() or None,
            contractor_postal_code=str(data.get("contractor_postal_code") or "").strip() or None,
            contractor_city=str(data.get("contractor_city") or "").strip() or None,
            contractor_country=str(data.get("contractor_country") or "Deutschland").strip() or "Deutschland",
        )
        db.add(contractor)
        db.flush()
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
            street=str(data.get("street") or "").strip() or None,
            house_number=str(data.get("house_number") or "").strip() or None,
            postal_code=str(data.get("postal_code") or "").strip() or None,
            city=str(data.get("city") or "").strip() or None,
            country=str(data.get("country") or "Deutschland").strip() or "Deutschland",
            status="active",
            notes=str(data.get("notes") or "").strip() or None,
        )
        db.add(customer)
        db.flush()
        item.entity_kind = "kunde"
        item.prematch_entity_id = str(customer.id)
        item.prematch_label = customer.company_name
        item.matching_status = "matched"
        message = "kunde created and linked"

    elif action_type == "create_mandant":
        company_name = str(data.get("company_name") or data.get("name") or "").strip()
        if not company_name:
            raise ValueError("company_name required")
        customer = Customer(
            company_name=company_name[:255],
            company_name_normalized=_normalize_company_name(company_name)[:255],
            street=str(data.get("street") or data.get("sender_street") or "").strip() or None,
            house_number=str(data.get("house_number") or data.get("sender_hausnr") or "").strip() or None,
            postal_code=str(data.get("postal_code") or data.get("sender_plz") or "").strip() or None,
            city=str(data.get("city") or data.get("sender_city") or "").strip() or None,
            country=str(data.get("country") or data.get("sender_country") or "Deutschland").strip() or "Deutschland",
            status="active",
            notes="created_from_mail_stage_mandant",
        )
        db.add(customer)
        db.flush()
        item.entity_kind = "kunde"
        item.prematch_entity_id = str(customer.id)
        item.prematch_label = customer.company_name
        item.matching_status = "matched"
        message = "mandant created (as customer) and linked"

    elif action_type == "create_lieferant":
        supplier_name = str(data.get("name") or "").strip()
        if not supplier_name:
            raise ValueError("name required")
        supplier = Supplier(
            name=supplier_name[:255],
            name_normalized=_normalize_company_name(supplier_name)[:255],
            email=str(data.get("email") or item.sender_email or "").strip() or None,
            phone=str(data.get("phone") or "").strip() or None,
            status="active",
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
        contact = CustomerContact(
            customer_id=UUID(customer_id),
            first_name=str(data.get("first_name") or "").strip() or None,
            last_name=last_name[:255],
            email=str(data.get("email") or item.sender_email or "").strip() or None,
            phone=str(data.get("phone") or "").strip() or None,
            position=str(data.get("position") or "").strip() or None,
            notes=str(data.get("notes") or "").strip() or None,
            active=True,
        )
        db.add(contact)
        message = "kundenkontakt created"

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
        item.classification_type = "other_proof"
        item.matching_status = "needs_review"
        message = "mahnung workflow status marked"

    elif action_type == "mark_schein_processed":
        item.classification_type = "other_proof"
        item.matching_status = "matched" if item.prematch_entity_id else "needs_review"
        message = "schein processed marker updated"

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
    *,
    only_ready: bool,
    min_matching_score: float | None,
    allow_manual_without_ocr: bool = False,
) -> None:
    if item.processing_state != "staged":
        raise ValueError("item_not_staged")
    if only_ready and _effective_doc_type_code(item.classification_type) not in READY_CLASSIFICATIONS:
        raise ValueError("classification_not_ready")
    effective_code = _effective_doc_type_code(item.classification_type)
    if not allow_manual_without_ocr and effective_code not in {"other", "other_proof"}:
        missing_ocr = db.execute(
            select(func.count(MailStageAttachment.id)).where(
                MailStageAttachment.mail_stage_item_id == item.id,
                MailStageAttachment.deleted_at.is_(None),
                or_(
                    MailStageAttachment.ocr_status != "done",
                    MailStageAttachment.ocr_text.is_(None),
                ),
            )
        ).scalar_one()
        if int(missing_ocr or 0) > 0:
            raise ValueError("ocr_not_ready")
    if not item.prematch_entity_id:
        raise ValueError("prematch_entity_missing")
    if min_matching_score is not None and (item.matching_score or 0.0) < float(min_matching_score):
        raise ValueError("matching_score_below_threshold")


def confirm_stage_item(
    db: Session,
    *,
    item_id: UUID,
    only_ready: bool = True,
    min_matching_score: float | None = None,
    allow_manual_without_ocr: bool = False,
) -> tuple[MailStageItem, MailStageActionEvent]:
    item = db.get(MailStageItem, item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")
    _validate_confirmable(
        db,
        item,
        only_ready=only_ready,
        min_matching_score=min_matching_score,
        allow_manual_without_ocr=allow_manual_without_ocr,
    )
    item, event = apply_stage_item_action(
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
    item.processing_state = "matched_confirmed"
    item.committed_at = datetime.now(UTC)
    _persist_stage_item_to_storage(db, item=item)
    db.commit()
    db.refresh(item)
    db.refresh(event)
    return item, event


def batch_confirm_stage_items(
    db: Session,
    *,
    item_ids: list[UUID],
    batch_size: int = 50,
    only_ready: bool = True,
    min_matching_score: float | None = None,
    allow_manual_without_ocr: bool = False,
) -> dict[str, Any]:
    ids = [UUID(str(i)) for i in item_ids]
    if not ids:
        return {
            "total_requested": 0,
            "total_processed": 0,
            "total_failed": 0,
            "total_skipped": 0,
            "chunks": [],
        }

    chunks: list[dict[str, Any]] = []
    total_processed = 0
    total_failed = 0
    total_skipped = 0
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
        skipped = 0
        failed_item_ids: list[str] = []
        skipped_item_ids: list[str] = []

        for sub_id in sub_ids:
            row = rows_by_id.get(sub_id)
            if row is None:
                failed += 1
                failed_item_ids.append(str(sub_id))
                continue
            try:
                _validate_confirmable(
                    db,
                    row,
                    only_ready=only_ready,
                    min_matching_score=min_matching_score,
                    allow_manual_without_ocr=allow_manual_without_ocr,
                )
                apply_stage_item_action(
                    db,
                    item_id=row.id,
                    action_type="link_entity",
                    payload={
                        "entity_id": row.prematch_entity_id,
                        "entity_kind": row.entity_kind,
                        "label": row.prematch_label,
                    },
                    auto_commit=False,
                )
                row.processing_state = "matched_confirmed"
                row.committed_at = datetime.now(UTC)
                _persist_stage_item_to_storage(db, item=row)
                processed += 1
            except ValueError as exc:
                if str(exc) == "item_not_staged":
                    skipped += 1
                    skipped_item_ids.append(str(row.id))
                    continue
                failed += 1
                failed_item_ids.append(str(row.id))
        db.commit()
        chunks.append(
            {
                "batch_index": batch_index,
                "requested": len(sub_ids),
                "processed": processed,
                "failed": failed,
                "failed_item_ids": failed_item_ids,
                "skipped_item_ids": skipped_item_ids,
            }
        )
        total_processed += processed
        total_failed += failed
        total_skipped += skipped

    return {
        "total_requested": len(ids),
        "total_processed": int(total_processed),
        "total_failed": int(total_failed),
        "total_skipped": int(total_skipped),
        "chunks": chunks,
    }


def batch_commit_stage_items(
    db: Session,
    *,
    item_ids: list[UUID],
    batch_size: int = 50,
    only_ready: bool = True,
) -> dict[str, Any]:
    ids = [UUID(str(i)) for i in item_ids]
    chunks: list[dict[str, Any]] = []
    total_processed = 0
    total_failed = 0
    if not ids:
        return {"total_requested": 0, "total_processed": 0, "total_failed": 0, "remaining": 0, "chunks": []}

    step = max(1, min(batch_size, 100))
    for batch_index, start in enumerate(range(0, len(ids), step), start=1):
        sub_ids = ids[start : start + step]
        rows = db.execute(
            select(MailStageItem).where(
                MailStageItem.id.in_(sub_ids),
                MailStageItem.deleted_at.is_(None),
            )
        ).scalars().all()
        processed = 0
        failed = 0
        failed_item_ids: list[str] = []
        for row in rows:
            try:
                with db.begin_nested():
                    if row.processing_state == "committed":
                        continue
                    if only_ready and _effective_doc_type_code(row.classification_type) not in READY_CLASSIFICATIONS:
                        raise ValueError("classification_not_ready")
                    row.processing_state = "committed"
                    row.committed_at = datetime.now(UTC)
                    _persist_stage_item_to_storage(db, item=row)
                    _create_action_event(
                        db,
                        item_id=row.id,
                        action_type="batch_commit",
                        status="ok",
                        message="stage item committed and persisted to mail_storage",
                        payload={"classification_type": row.classification_type},
                    )
                processed += 1
            except Exception:
                failed += 1
                failed_item_ids.append(str(row.id))
        db.commit()
        chunks.append(
            {
                "batch_index": batch_index,
                "requested": len(sub_ids),
                "processed": processed,
                "failed": failed,
                "failed_item_ids": failed_item_ids,
            }
        )
        total_processed += processed
        total_failed += failed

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
        "total_requested": len(ids),
        "total_processed": int(total_processed),
        "total_failed": int(total_failed),
        "remaining": int(remaining),
        "chunks": chunks,
    }


def list_mail_archive(
    db: Session,
    *,
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    processing_state: str | None = None,
    limit: int = 200,
) -> list[MailStorage]:
    stmt = select(MailStorage).where(MailStorage.deleted_at.is_(None))
    if classification_type:
        normalized = _effective_doc_type_code(classification_type)
        aliases = _classification_aliases(normalized)
        stmt = stmt.where(MailStorage.classification_type.in_(aliases))
    if entity_kind:
        stmt = stmt.where(MailStorage.entity_kind == entity_kind)
    if processing_state:
        stmt = stmt.where(MailStorage.processing_state == processing_state)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                MailStorage.message_subject.ilike(needle),
                MailStorage.message_sender_name.ilike(needle),
                MailStorage.message_sender_email.ilike(needle),
                MailStorage.message_text.ilike(needle),
            )
        )
    stmt = stmt.order_by(MailStorage.created_at.desc()).limit(max(1, min(limit, 1000)))
    return db.execute(stmt).scalars().all()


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


def list_mailbox_messages(
    db: Session,
    *,
    mailbox: str | None = None,
    folder_id: str | None = None,
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 200,
    offset: int = 0,
) -> list[DocumentsEmail]:
    stmt = select(DocumentsEmail).where(
        DocumentsEmail.deleted_at.is_(None),
        DocumentsEmail.processing_state.in_(["matched_confirmed", "committed"]),
    )
    if mailbox:
        stmt = stmt.where(DocumentsEmail.mailbox == mailbox)
    if folder_id:
        stmt = stmt.where(DocumentsEmail.folder_id_o365 == folder_id)
    if classification_type:
        normalized = _effective_doc_type_code(classification_type)
        aliases = _classification_aliases(normalized)
        stmt = stmt.where(DocumentsEmail.classification_type.in_(aliases))
    if entity_kind:
        stmt = stmt.where(DocumentsEmail.entity_kind == entity_kind)
    if date_from:
        stmt = stmt.where(DocumentsEmail.message_date >= date_from)
    if date_to:
        stmt = stmt.where(DocumentsEmail.message_date <= date_to)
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
    stmt = stmt.order_by(DocumentsEmail.message_date.desc(), DocumentsEmail.created_at.desc())
    stmt = stmt.limit(max(1, min(limit, 1000))).offset(max(0, int(offset)))
    return db.execute(stmt).scalars().all()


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
        effective_code = _effective_doc_type_code(item.classification_type)
        if effective_code not in INVOICE_CLASSIFICATIONS:
            raise ValueError("Attachment is not classified as invoice")
        doc_type_code = CLASSIFICATION_TO_DOC_TYPE.get(item.classification_type) or effective_code
        doc_type_id = _resolve_document_type_id(db, doc_type_code or "")
        if not doc_type_id:
            raise ValueError("Invoice document type missing")
        file_path = Path(att.storage_path)
        if not file_path.exists():
            raise ValueError("Attachment file missing")
        doc = Document(
            document_type_id=doc_type_id,
            file_path=str(file_path),
            original_filename=att.attachment_name,
            mime_type=att.mime_type or "application/octet-stream",
            size_bytes=att.size_bytes,
            source=DocumentSource.email.value,
            owner_kind=OwnerKind.supplier.value if item.entity_kind == "lieferant" else OwnerKind.contractor.value,
            owner_id=UUID(item.prematch_entity_id) if item.prematch_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", item.prematch_entity_id) else None,
            content_hash=att.file_hash,
            ocr_text=att.ocr_text,
            review_status=ReviewStatus.classified.value,
            status=DocumentStatus.assigned.value,
            notes=f"mail_stage_item={item.id}",
        )
        db.add(doc)
        db.flush()
    invoice_row = document_invoices.upsert_invoice_by_document_id(
        db,
        document_id=doc.id,
        payload=payload,
        source_stage_item_id=item.id,
    )
    return {
        "document_id": str(doc.id),
        "invoice_id": str(invoice_row.id),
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
