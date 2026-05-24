#!/usr/bin/env python3
"""Full Scheine orphan audit: canonical path check, import source, mail grouping.

Usage:
    cd /root/askb/backend && .venv/bin/python scripts/audit_scheine_orphans.py
    cd /root/askb/backend && .venv/bin/python scripts/audit_scheine_orphans.py --output /tmp/scheine_audit.json
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import or_, select, text

from app.core.db import SessionLocal
from app.models.document import Document, DocumentType
from app.services import document_file_resolver as file_resolver
from app.services.document_scheine_paths import (
    audit_scheine_paths,
    classify_document_file_status,
    find_committed_path_by_hash,
    find_contractors_path_by_filename,
    resolve_scheine_fallback_path,
    _parse_notes,
)


def _parse_mail_path(file_path: str | None) -> tuple[str, str] | None:
    fp = str(file_path or "")
    if "/raw/email/" not in fp:
        return None
    rest = fp.split("/raw/email/", 1)[1]
    parts = rest.split("/")
    if len(parts) >= 2:
        return parts[0], parts[1]
    return None


def _ingested_via(doc: Document) -> str:
    if doc.import_item_id is not None:
        return "sharepoint_import"
    notes = str(doc.notes or "")
    if str(doc.source) == "email" or "/raw/email/" in str(doc.file_path or "") or "mail_stage_item=" in notes:
        return "mail_stage"
    return str(doc.source or "unknown")


def _canonical_on_disk(doc: Document) -> list[str]:
    notes = _parse_notes(doc.notes)
    found: list[str] = []
    for cand in (notes.get("canonical_filename"), doc.new_filename, doc.original_filename):
        name = str(cand or "").strip()
        if not name:
            continue
        path = find_contractors_path_by_filename(name)
        if path is not None:
            found.append(str(path))
    return found


def build_full_audit(db) -> dict:
    rows = db.execute(
        select(Document, DocumentType)
        .join(DocumentType, DocumentType.id == Document.document_type_id)
        .where(
            Document.deleted_at.is_(None),
            DocumentType.deleted_at.is_(None),
            or_(
                DocumentType.storage_data_table.in_(["documents_suscheine", "documents"]),
                (DocumentType.storage_data_table.is_(None)) & (DocumentType.storage_target_table.in_(["documents_suscheine", "documents"])),
            ),
        )
    ).all()

    primary_ok = 0
    rename_only = 0
    hash_fallback = 0
    missing = 0
    entries: list[dict] = []
    orphans: list[dict] = []

    for doc, dtype in rows:
        resolved = file_resolver.resolve_document_file(doc, db=db)
        status = classify_document_file_status(doc, resolved)
        canonical_paths = _canonical_on_disk(doc)
        hash_path = find_committed_path_by_hash(doc.content_hash)
        ingested = _ingested_via(doc)
        mail_ref = _parse_mail_path(doc.file_path)

        if status in ("ok", "ok_fallback") and resolved.source == "documents.file_path":
            primary_ok += 1
            bucket = "primary_ok"
        elif canonical_paths and status != "ok":
            rename_only += 1
            bucket = "rename_only"
        elif hash_path is not None and not Path(doc.file_path or "").is_file():
            hash_fallback += 1
            bucket = "hash_fallback"
        elif status in ("missing_file", "no_path"):
            missing += 1
            bucket = "missing"
        else:
            bucket = status

        item = {
            "document_id": str(doc.id),
            "original_filename": doc.original_filename,
            "owner_kind": str(doc.owner_kind),
            "owner_id": str(doc.owner_id) if doc.owner_id else None,
            "document_type_code": str(dtype.code),
            "document_type_label": dtype.label_de,
            "ingested_via": ingested,
            "file_status": status,
            "bucket": bucket,
            "file_path": doc.file_path,
            "canonical_on_disk": canonical_paths,
            "hash_fallback_path": str(hash_path) if hash_path else None,
            "mailbox": mail_ref[0] if mail_ref else None,
            "message_id_o365": mail_ref[1] if mail_ref else None,
            "sharepoint_item_id": doc.sharepoint_item_id,
        }
        entries.append(item)
        if "/raw/email/" in str(doc.file_path or ""):
            orphans.append(item)

    by_message: dict[str, list[dict]] = defaultdict(list)
    for o in orphans:
        key = f"{o.get('mailbox')}|{o.get('message_id_o365')}"
        by_message[key].append(o)

    path_audit = audit_scheine_paths(db, sample_limit=max(len(rows), 1000))

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "summary": {
            "total_scheine": len(rows),
            "primary_ok": primary_ok,
            "rename_only": rename_only,
            "hash_fallback": hash_fallback,
            "missing": missing,
            "raw_email_orphans": len(orphans),
            "unique_orphan_messages": len(by_message),
            "ingested_via_counts": {
                k: sum(1 for e in entries if e["ingested_via"] == k)
                for k in sorted({e["ingested_via"] for e in entries})
            },
            "path_audit_ok": path_audit["summary"]["ok"],
            "path_audit_issues": path_audit["summary"]["with_issues"],
        },
        "orphan_messages": [
            {
                "mailbox": key.split("|", 1)[0],
                "message_id_o365": key.split("|", 1)[1],
                "documents": docs,
            }
            for key, docs in sorted(by_message.items())
        ],
        "orphans": orphans,
        "path_audit_issues": path_audit.get("issues", []),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=None, help="Write JSON report to file")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        report = build_full_audit(db)
    finally:
        db.close()

    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(payload, encoding="utf-8")
        print(f"wrote {args.output}")
    else:
        print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
