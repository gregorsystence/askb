#!/usr/bin/env python3
"""Reset mail-import Scheine orphans for re-import via mail_to_classify.

Usage:
    .venv/bin/python scripts/reset_mail_scheine_for_reimport.py --all-orphans
    .venv/bin/python scripts/reset_mail_scheine_for_reimport.py --all-missing-files
    .venv/bin/python scripts/reset_mail_scheine_for_reimport.py --message-id <id> --apply
    .venv/bin/python scripts/reset_mail_scheine_for_reimport.py --all-missing-files --apply --trigger-scan
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import delete, or_, select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models.document import Document, DocumentType
from app.models.documents_email import DocumentsEmail
from app.models.mail_to_classify import MailToClassify
from app.services import document_file_resolver as file_resolver
from app.services.document_scheine_paths import classify_document_file_status
from app.services.email_stage import sync_mailbox_to_classify_queue
from app.services.graph_mail import GraphMailClient, GraphMailError


def graph_mailbox_for_path_segment(path_mailbox: str | None) -> str:
    settings = get_settings()
    configured = str(settings.ms_graph_mailbox_user or "kai@askb.eu").strip()
    segment = str(path_mailbox or "").strip()
    if not segment or segment == configured:
        return configured
    # Historical stage paths used a short mailbox slug (e.g. kaiaskbeu).
    return configured


def parse_mail_path(file_path: str | None) -> tuple[str, str] | None:
    fp = str(file_path or "")
    if "/raw/email/" not in fp:
        return None
    rest = fp.split("/raw/email/", 1)[1]
    parts = rest.split("/")
    if len(parts) >= 2:
        return parts[0], parts[1]
    return None


def list_orphan_messages(db) -> list[tuple[str, str]]:
    rows = db.execute(
        select(Document.file_path)
        .join(DocumentType, DocumentType.id == Document.document_type_id)
        .where(
            Document.deleted_at.is_(None),
            DocumentType.deleted_at.is_(None),
            or_(
                DocumentType.storage_data_table.in_(["documents_suscheine", "documents"]),
                (DocumentType.storage_data_table.is_(None)) & (DocumentType.storage_target_table.in_(["documents_suscheine", "documents"])),
            ),
            Document.file_path.like("%/raw/email/%"),
        )
    ).scalars().all()
    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, str]] = []
    for fp in rows:
        parsed = parse_mail_path(fp)
        if parsed and parsed not in seen:
            seen.add(parsed)
            out.append(parsed)
    return sorted(out)


def list_missing_file_documents(db) -> list[Document]:
    rows = db.execute(
        select(Document)
        .join(DocumentType, DocumentType.id == Document.document_type_id)
        .where(Document.deleted_at.is_(None), DocumentType.deleted_at.is_(None))
        .order_by(Document.created_at.desc())
    ).scalars().all()
    missing: list[Document] = []
    for doc in rows:
        resolved = file_resolver.resolve_document_file(doc, db=db)
        status = classify_document_file_status(doc, resolved)
        if status in {"missing_file", "no_path"}:
            missing.append(doc)
    return missing


def soft_delete_documents(db, docs: list[Document], *, apply: bool) -> list[str]:
    now = datetime.now(UTC)
    ids = [str(doc.id) for doc in docs]
    if apply:
        for doc in docs:
            doc.deleted_at = now
    return ids


def reset_mail_message(
    db,
    *,
    path_mailbox: str,
    graph_mailbox: str,
    message_id: str,
    apply: bool,
    include_all_document_types: bool = False,
) -> dict:
    now = datetime.now(UTC)
    doc_stmt = (
        select(Document)
        .join(DocumentType, DocumentType.id == Document.document_type_id)
        .where(
            Document.deleted_at.is_(None),
            Document.file_path.like(f"%/{message_id}/%"),
        )
    )
    if not include_all_document_types:
        doc_stmt = doc_stmt.where(
            or_(
                DocumentType.storage_data_table.in_(["documents_suscheine", "documents"]),
                (DocumentType.storage_data_table.is_(None)) & (DocumentType.storage_target_table.in_(["documents_suscheine", "documents"])),
            ),
        )
    docs = db.execute(doc_stmt).scalars().all()

    doc_ids = [str(d.id) for d in docs]
    emails = db.execute(
        select(DocumentsEmail).where(
            DocumentsEmail.mailbox == graph_mailbox,
            DocumentsEmail.message_id_o365 == message_id,
            DocumentsEmail.deleted_at.is_(None),
        )
    ).scalars().all()

    existing_queue = db.execute(
        select(MailToClassify).where(
            MailToClassify.mailbox == graph_mailbox,
            MailToClassify.message_id_o365 == message_id,
        )
    ).scalar_one_or_none()

    meta = {
        "path_mailbox": path_mailbox,
        "graph_mailbox": graph_mailbox,
        "message_id_o365": message_id,
        "documents_found": len(docs),
        "document_ids": doc_ids,
        "documents_emails_found": len(emails),
        "mail_to_classify_existed": existing_queue is not None,
        "applied": False,
    }

    if not apply:
        meta["would_soft_delete_documents"] = doc_ids
        meta["would_soft_delete_documents_emails"] = [str(e.id) for e in emails]
        meta["would_upsert_mail_to_classify"] = True
        return meta

    for doc in docs:
        doc.deleted_at = now
    for email in emails:
        email.deleted_at = now

    db.execute(
        delete(MailToClassify).where(
            MailToClassify.mailbox == graph_mailbox,
            MailToClassify.message_id_o365 == message_id,
        )
    )
    db.execute(
        delete(MailToClassify).where(
            MailToClassify.mailbox == path_mailbox,
            MailToClassify.message_id_o365 == message_id,
        )
    )

    hint_filename = docs[0].original_filename if docs else None
    queue_row = MailToClassify(
        mailbox=graph_mailbox,
        message_id_o365=message_id,
        subject=hint_filename,
        has_attachments=True,
        status="pending",
        last_mailbox_scan_at=now,
        notes="reset_mail_scheine_for_reimport",
    )
    db.add(queue_row)
    meta["applied"] = True
    meta["mail_to_classify_created"] = True
    return meta


def reset_all_missing_files(db, *, apply: bool) -> dict:
    missing_docs = list_missing_file_documents(db)
    message_targets: dict[tuple[str, str], list[Document]] = {}
    standalone: list[Document] = []
    for doc in missing_docs:
        parsed = parse_mail_path(doc.file_path)
        if parsed:
            message_targets.setdefault(parsed, []).append(doc)
        else:
            standalone.append(doc)

    results: list[dict] = []
    for (path_mailbox, message_id), docs in sorted(message_targets.items()):
        graph_mailbox = graph_mailbox_for_path_segment(path_mailbox)
        result = reset_mail_message(
            db,
            path_mailbox=path_mailbox,
            graph_mailbox=graph_mailbox,
            message_id=message_id,
            apply=apply,
            include_all_document_types=True,
        )
        result["missing_documents_in_group"] = [str(d.id) for d in docs]
        results.append(result)

    standalone_ids = soft_delete_documents(db, standalone, apply=apply)
    if standalone:
        results.append(
            {
                "standalone_orphans": standalone_ids,
                "documents_found": len(standalone),
                "applied": bool(apply),
                "mail_to_classify_created": False,
            }
        )
    return {
        "missing_documents_total": len(missing_docs),
        "message_groups": len(message_targets),
        "standalone_orphans": len(standalone),
        "results": results,
    }


def main() -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser()
    parser.add_argument("--mailbox", default=settings.ms_graph_mailbox_user or "kaiaskbeu")
    parser.add_argument("--message-id", action="append", default=[], help="O365 message id (repeatable)")
    parser.add_argument("--all-orphans", action="store_true", help="Reset all raw/email orphan messages")
    parser.add_argument("--all-missing-files", action="store_true", help="Reset all documents with missing files")
    parser.add_argument("--exclude-message-id", action="append", default=[], help="Skip message ids")
    parser.add_argument("--apply", action="store_true", help="Persist changes (default: dry-run)")
    parser.add_argument("--trigger-scan", action="store_true", help="Run mailbox metadata scan after apply")
    args = parser.parse_args()

    db = SessionLocal()
    report: dict = {"apply": bool(args.apply), "results": [], "scan": None}
    try:
        if args.all_missing_files:
            report = {"apply": bool(args.apply), **reset_all_missing_files(db, apply=bool(args.apply))}
        elif args.all_orphans:
            targets = list_orphan_messages(db)
        elif args.message_id:
            graph_mb = graph_mailbox_for_path_segment(str(args.mailbox).strip())
            targets = [(str(args.mailbox).strip(), mid) for mid in args.message_id]
        else:
            print("Provide --message-id, --all-orphans, or --all-missing-files", file=sys.stderr)
            return 2

        if not args.all_missing_files:
            exclude = set(args.exclude_message_id or [])
            for path_mailbox, message_id in targets:
                if message_id in exclude:
                    continue
                graph_mailbox = graph_mailbox_for_path_segment(path_mailbox)
                result = reset_mail_message(
                    db,
                    path_mailbox=path_mailbox,
                    graph_mailbox=graph_mailbox,
                    message_id=message_id,
                    apply=bool(args.apply),
                )
                report["results"].append(result)

        if args.apply:
            db.commit()
            if args.trigger_scan:
                graph_mailbox = graph_mailbox_for_path_segment(str(args.mailbox).strip())
                try:
                    client = GraphMailClient()
                    report["scan"] = sync_mailbox_to_classify_queue(
                        db,
                        mailbox=graph_mailbox,
                        client=client,
                        apply=True,
                        full=True,
                    )
                    db.commit()
                except GraphMailError as exc:
                    report["scan_error"] = str(exc)
        else:
            db.rollback()
    finally:
        db.close()

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
