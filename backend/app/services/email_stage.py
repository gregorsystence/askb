"""Stage-1 mailbox ingestion, classification and prematching."""
from __future__ import annotations

import hashlib
import logging
import re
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
from app.models.document import Document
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
from app.services.graph_mail import GraphMailClient
from app.services.text_extraction import extract_text_from_pdf_bytes

settings = get_settings()
logger = logging.getLogger(__name__)

CLASSIFICATION_TYPES = {
    "stundenzettel_subunternehmer",
    "stundenabrechnung_kunde",
    "eingangsrechnung_subunternehmer",
    "eingangsrechnung_lieferant",
    "mahnungseingang",
    "bestellung_kunde",
    "scheine_subunternehmer",
    "sonstiges",
}
ENTITY_KINDS = {"subunternehmer", "kunde", "lieferant", "unknown"}
MATCHING_STATUSES = {"matched", "unmatched", "needs_review"}
RUN_STATUSES = {"queued", "running", "paused", "done", "failed", "cancelled"}
ACTION_TYPES = {
    "link_entity",
    "create_subunternehmer",
    "create_kunde",
    "create_lieferant",
    "create_kundenkontakt",
    "create_eingangsrechnung",
    "mark_mahnung",
    "mark_schein_processed",
}

READY_CLASSIFICATIONS = {
    "stundenzettel_subunternehmer",
    "stundenabrechnung_kunde",
    "eingangsrechnung_subunternehmer",
    "eingangsrechnung_lieferant",
    "bestellung_kunde",
    "scheine_subunternehmer",
    "mahnungseingang",
}


def _normalize(value: str | None) -> str:
    if not value:
        return ""
    s = unicodedata.normalize("NFKD", value.strip().lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", s)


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


def _classify_message(subject: str | None, sender: str | None, attachment_names: list[str]) -> str:
    hay = " ".join([subject or "", sender or "", " ".join(attachment_names)]).lower()
    if any(k in hay for k in ("stundenzettel", "timesheet", "hours", "godziny")):
        if any(k in hay for k in ("kunde", "customer")):
            return "stundenabrechnung_kunde"
        return "stundenzettel_subunternehmer"
    if any(k in hay for k in ("rechnung", "invoice", "faktura")):
        if any(k in hay for k in ("subunternehmer", "su")):
            return "eingangsrechnung_subunternehmer"
        return "eingangsrechnung_lieferant"
    if any(k in hay for k in ("bestellung", "purchase order", "po-")):
        return "bestellung_kunde"
    if any(k in hay for k in ("schein", "a1", "versicherung", "steuerbescheinigung")):
        return "scheine_subunternehmer"
    return "sonstiges"


def _entity_from_classification(classification: str) -> str:
    if classification in {"stundenzettel_subunternehmer", "eingangsrechnung_subunternehmer", "scheine_subunternehmer"}:
        return "subunternehmer"
    if classification == "eingangsrechnung_lieferant":
        return "lieferant"
    if classification in {"stundenabrechnung_kunde", "bestellung_kunde"}:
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
    root = Path(settings.documents_storage_root).parent / "mail-stage1"
    root.mkdir(parents=True, exist_ok=True)
    sub = root / _normalize(mailbox) / _normalize(message_id)
    sub.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^a-zA-Z0-9_.-]+", "_", file_name or "attachment.bin")
    target = sub / safe_name
    target.write_bytes(data)
    return str(target)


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
            select(Document.id).where(
                Document.content_hash == sha,
                Document.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        duplicate_stage = db.execute(
            select(MailStageAttachment.id).where(
                MailStageAttachment.file_hash == sha,
                MailStageAttachment.mail_stage_item_id != item.id,
                MailStageAttachment.deleted_at.is_(None),
            )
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
    row = db.execute(select(MailStageMailboxState).where(MailStageMailboxState.mailbox == mailbox)).scalar_one_or_none()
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
    attachment_names: list[str],
    signature_text: str | None,
) -> tuple[str | None, str | None, float | None, str | None, str]:
    tokens = [
        _normalize(sender_email),
        _normalize(subject),
        _normalize(" ".join(attachment_names)),
        _normalize(signature_text),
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

    if entity_kind == "kunde":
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


def update_run_status(db: Session, *, run_id: UUID, status: str) -> MailStageRun:
    if status not in RUN_STATUSES:
        raise ValueError("Unsupported run status")
    run = get_stage_run(db, run_id)
    run.status = status
    if status == "running" and run.started_at is None:
        run.started_at = datetime.now(UTC)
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
                            select(MailStageItem).where(
                                MailStageItem.mailbox == run.mailbox,
                                MailStageItem.message_id == msg.id,
                                MailStageItem.deleted_at.is_(None),
                            )
                        ).scalar_one_or_none()
                        raw_attachment_meta = client.list_attachments(run.mailbox, msg.id)
                        non_inline_attachment_meta = [a for a in raw_attachment_meta if not a.is_inline]
                        if existing:
                            existing.run_id = run.id
                            existing.source_folder_id = folder_id
                            existing.source_folder_path = folder_path
                            existing.source_folder_name = folder_path.split("/")[-1] if folder_path else folder_id
                            existing.graph_parent_folder_id = msg.parent_folder_id or folder_id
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
                            run.total_already_present += 1
                            continue

                        attachment_names = [a.name for a in non_inline_attachment_meta if a.name]
                        classification = _classify_message(msg.subject, msg.sender_email, attachment_names)
                        entity_kind = _entity_from_classification(classification)
                        signature = _extract_signature(msg.body_preview)
                        prematch_entity_id, prematch_label, prematch_confidence, prematch_reason, matching_status = _prematch_entity(
                            db,
                            entity_kind=entity_kind,
                            sender_email=msg.sender_email,
                            subject=msg.subject,
                            attachment_names=attachment_names,
                            signature_text=signature,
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
        stmt = stmt.where(MailStageItem.classification_type == classification_type)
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
    return db.execute(stmt).scalars().all()


def update_stage_item(db: Session, *, item_id: UUID, patch: dict[str, Any]) -> MailStageItem:
    item = db.get(MailStageItem, item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")

    if patch.get("classification_type") is not None:
        v = str(patch["classification_type"]).strip()
        if v not in CLASSIFICATION_TYPES:
            raise ValueError("Unsupported classification_type")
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
    if "mahnung" in text_low or "zahlungserinnerung" in text_low:
        cls = "mahnungseingang"
    elif any(token in f"{name_low} {text_low}" for token in ("rechnung", "invoice", "faktura")):
        cls = "eingangsrechnung_subunternehmer" if sub_hint else "eingangsrechnung_lieferant"
    elif any(token in f"{name_low} {text_low}" for token in ("stundenzettel", "timesheet", "godziny")):
        cls = "stundenzettel_subunternehmer"
    else:
        cls = "sonstiges"
    return {
        "invoice_no": invoice_no,
        "amount_hint": amount,
        "supplier_hint": supplier_hint,
        "subunternehmer_hint": sub_hint,
        "text_length": len(text),
        "classification_hint": cls,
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


def _persist_stage_item_to_storage(db: Session, *, item: MailStageItem) -> MailStorage:
    attachments = db.execute(
        select(MailStageAttachment).where(
            MailStageAttachment.mail_stage_item_id == item.id,
            MailStageAttachment.deleted_at.is_(None),
        )
    ).scalars().all()

    attachment_json = [
        {
            "name": a.attachment_name,
            "mime_type": a.mime_type,
            "size_bytes": a.size_bytes,
            "file_hash": a.file_hash,
            "existing_document_id": a.existing_document_id,
            "is_duplicate": a.is_duplicate,
            "storage_path": a.storage_path,
        }
        for a in attachments
    ]

    storage = db.execute(
        select(MailStorage).where(
            MailStorage.message_mailbox == item.mailbox,
            MailStorage.message_id_o365 == item.message_id,
            MailStorage.deleted_at.is_(None),
        )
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
                storage_path=att.storage_path,
                ocr_text=att.ocr_text,
                ocr_status=att.ocr_status,
                text_is_empty=att.text_is_empty,
                extracted_features_json=att.extracted_features,
                existing_document_id=att.existing_document_id,
                is_duplicate=att.is_duplicate,
            )
        )
    db.flush()
    return storage


def _recompute_item_matching(db: Session, item: MailStageItem) -> None:
    attachments = list_stage_attachments(db, item.id)
    confidence = item.prematch_confidence or 0.0
    reasons: list[str] = []

    if item.sender_email:
        sender_low = item.sender_email.strip().lower()
        contractor_hit = db.execute(
            select(Contractor.id).where(Contractor.contractor_email.ilike(sender_low), Contractor.deleted_at.is_(None))
        ).scalar_one_or_none()
        supplier_hit = db.execute(
            select(Supplier.id).where(Supplier.email.ilike(sender_low), Supplier.deleted_at.is_(None))
        ).scalar_one_or_none()
        if contractor_hit:
            confidence = max(confidence, 0.9)
            item.entity_kind = "subunternehmer"
            item.prematch_entity_id = str(contractor_hit)
            reasons.append("sender_email_matches_subunternehmer")
        if supplier_hit:
            confidence = max(confidence, 0.9)
            item.entity_kind = "lieferant"
            item.prematch_entity_id = str(supplier_hit)
            reasons.append("sender_email_matches_lieferant")

    hash_matches = sum(1 for a in attachments if a.existing_document_id)
    if hash_matches:
        confidence = max(confidence, 0.99)
        reasons.append("exact_file_hash_match")

    feature_classes = [a.extracted_classification for a in attachments if a.extracted_classification]
    if feature_classes:
        # Most frequent extracted class wins if not manually matched.
        best_class = max(set(feature_classes), key=feature_classes.count)
        if item.classification_type in {"sonstiges", "eingangsrechnung_subunternehmer", "eingangsrechnung_lieferant"}:
            item.classification_type = best_class
        reasons.append("ocr_feature_classification")

    item.matching_score = round(min(max(confidence, 0.0), 0.99), 3)
    item.matching_quality = _quality_from_score(item.matching_score)
    item.matching_reasons = {"reasons": reasons}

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
            payload = Path(att.storage_path).read_bytes()
            name_low = (att.attachment_name or "").lower()
            extracted_text = None
            if name_low.endswith(".pdf"):
                extracted_text = (extract_text_from_pdf_bytes(payload) or "")[:20000]
            text_is_empty = len((extracted_text or "").strip()) < 20
            features = _extract_attachment_features(attachment_name=att.attachment_name, ocr_text=extracted_text)

            att.ocr_text = extracted_text or None
            att.text_is_empty = text_is_empty
            att.extracted_features = features
            att.extracted_classification = features.get("classification_hint")
            att.ocr_status = "done"
            _recompute_item_matching(db, item)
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
            select(Document.id).where(
                Document.content_hash == att.file_hash,
                Document.deleted_at.is_(None),
            )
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
        item.classification_type = "eingangsrechnung_subunternehmer"
        item.matching_status = "matched" if contractor_id else item.matching_status
        message = "eingangsrechnung entry created"

    elif action_type == "mark_mahnung":
        item.classification_type = "mahnungseingang"
        item.matching_status = "needs_review"
        message = "mahnung workflow status marked"

    elif action_type == "mark_schein_processed":
        item.classification_type = "scheine_subunternehmer"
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
    db.commit()
    db.refresh(item)
    db.refresh(event)
    return item, event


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

    step = max(1, min(batch_size, 200))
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
                    if only_ready and row.classification_type not in READY_CLASSIFICATIONS:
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
                MailStageItem.classification_type == "sonstiges",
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
