#!/usr/bin/env python3
"""Repair missing invoice PDF files by re-downloading from Microsoft Graph.

For committed documents_invoices rows whose physical file is absent on disk,
this script:
  1. Fetches the original mail attachments via Graph (using stored mailbox +
     message_id_o365).
  2. Writes the bytes to the existing file_path (no DB row changes needed).
  3. Verifies SHA-256 against content_hash.
  4. Resets SharePoint copy status to "pending" and triggers a direct upload.

The script is batch-based and resume-safe: already-restored files are skipped
on the next run.

Usage:
    # Dry-run — no writes, no Graph calls:
    PYTHONPATH=/root/askb/backend .venv/bin/python scripts/repair_fetch_missing_invoice_files.py

    # Apply in background (recommended):
    nohup PYTHONPATH=/root/askb/backend .venv/bin/python \\
        scripts/repair_fetch_missing_invoice_files.py --apply \\
        >> logs/repair_fetch_files_$(date +%Y%m%d_%H%M%S).log 2>&1 &

    # Repair all (not just 24.05–29.05 window):
    ... --apply --all

    # Single invoice:
    ... --apply --invoice-id <uuid>

    # Skip SharePoint upload step:
    ... --apply --skip-sharepoint
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
import time
from datetime import UTC, datetime, date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.models.document_invoice import DocumentInvoice
from app.services import document_file_resolver as file_resolver
from app.services.graph_mail import GraphMailClient, GraphMailError, GraphAttachmentMeta

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-5s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    stream=sys.stdout,
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Date window for the faulty commit period
# ---------------------------------------------------------------------------

REPAIR_DATE_FROM = datetime(2026, 5, 24, tzinfo=UTC)
REPAIR_DATE_TO   = datetime(2026, 5, 30, tzinfo=UTC)  # exclusive upper bound


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _file_missing(db: Session, row: DocumentInvoice) -> bool:
    """True when the committed invoice has no accessible physical file."""
    try:
        resolved = file_resolver.resolve_invoice_file(db, row)
        return not (resolved.exists and resolved.path)
    except Exception:
        return True


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _match_attachment(
    attachments: list[GraphAttachmentMeta],
    *,
    original_filename: str | None,
    content_hash: str | None,
) -> GraphAttachmentMeta | None:
    """Return best-matching Graph attachment for a committed invoice row."""
    orig = str(original_filename or "").strip().lower()

    # 1. Exact filename match
    if orig:
        for att in attachments:
            if not att.is_inline and str(att.name or "").strip().lower() == orig:
                return att

    # 2. First non-inline PDF
    pdfs = [
        att for att in attachments
        if not att.is_inline
        and (str(att.content_type or "").lower().startswith("application/pdf")
             or str(att.name or "").lower().endswith(".pdf"))
    ]
    if pdfs:
        return pdfs[0]

    # 3. Any non-inline file attachment
    non_inline = [att for att in attachments if not att.is_inline]
    if non_inline:
        return non_inline[0]

    return None


def _sp_notes_dict(row: DocumentInvoice) -> dict[str, Any]:
    raw = str(row.notes or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _sp_notes_write(row: DocumentInvoice, patch: dict[str, Any]) -> None:
    meta = _sp_notes_dict(row)
    for key, value in patch.items():
        if value is None:
            meta.pop(key, None)
        else:
            meta[key] = value
    row.notes = json.dumps(meta, ensure_ascii=False)


def _mark_sharepoint_pending(row: DocumentInvoice) -> None:
    """Reset SharePoint status to pending (no-op if already done)."""
    meta = _sp_notes_dict(row)
    if str(meta.get("sharepoint_copy_status") or "") == "done" and str(meta.get("sharepoint_item_id") or "").strip():
        return
    _sp_notes_write(row, {
        "sharepoint_copy_status": "pending",
        "sharepoint_copy_next_retry_at": None,
        "sharepoint_copy_last_error": None,
    })


def _upload_to_sharepoint(db: Session, row: DocumentInvoice) -> str:
    """Upload restored file to SharePoint. Returns 'done', 'skipped', or 'error:<msg>'."""
    try:
        from app.services.email_stage import _try_sharepoint_copy_for_invoice_row
        year = int(row.invoice_date.year) if row.invoice_date else datetime.now(UTC).year
        ok = _try_sharepoint_copy_for_invoice_row(db, invoice=row, year=year)
        return "done" if ok else "pending"
    except Exception as exc:
        return f"error:{str(exc)[:120]}"


# ---------------------------------------------------------------------------
# Core repair logic
# ---------------------------------------------------------------------------

def _build_query(db: Session, *, all_rows: bool, invoice_id: str | None):
    stmt = select(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None))
    if invoice_id:
        from uuid import UUID
        stmt = stmt.where(DocumentInvoice.id == UUID(invoice_id))
    elif not all_rows:
        stmt = stmt.where(
            and_(
                DocumentInvoice.created_at >= REPAIR_DATE_FROM,
                DocumentInvoice.created_at < REPAIR_DATE_TO,
            )
        )
    return stmt.order_by(DocumentInvoice.created_at.asc())


def dry_run(db: Session, *, all_rows: bool, invoice_id: str | None) -> None:
    """Print inventory without touching anything."""
    stmt = _build_query(db, all_rows=all_rows, invoice_id=invoice_id)
    rows = db.execute(stmt).scalars().all()

    scope_label = (
        f"invoice_id={invoice_id}" if invoice_id
        else ("all (no date filter)" if all_rows else f"{REPAIR_DATE_FROM.date()} – {REPAIR_DATE_TO.date()}")
    )

    missing: list[dict] = []
    for row in rows:
        if not _file_missing(db, row):
            continue
        mailbox = str(row.mailbox or "").strip()
        msg_id = str(row.message_id_o365 or "").strip()
        sp_status = _sp_notes_dict(row).get("sharepoint_copy_status") or "pending"
        missing.append({
            "id": str(row.id),
            "invoice_nr": row.invoice_nr,
            "invoice_date": row.invoice_date.isoformat() if row.invoice_date else None,
            "sender": (row.sender_company or row.sender_name or "").strip() or None,
            "file_path": row.file_path,
            "mailbox": mailbox or None,
            "message_id_o365": msg_id or None,
            "reimportable": bool(mailbox and msg_id),
            "sharepoint_status": sp_status,
        })

    reimportable = [m for m in missing if m["reimportable"]]
    not_reimportable = [m for m in missing if not m["reimportable"]]
    sp_done = [m for m in missing if m["sharepoint_status"] == "done"]
    sp_pending = [m for m in missing if m["sharepoint_status"] != "done"]

    log.info("=== Dry-Run: fehlende Invoice-Dateien (%s) ===", scope_label)
    log.info("  Rows im Scope:                    %d", len(rows))
    log.info("  Davon Datei fehlt auf Disk:       %d", len(missing))
    log.info("  Davon reimportable:               %d", len(reimportable))
    log.info("  Davon NICHT reimportable:         %d", len(not_reimportable))
    log.info("  Davon SharePoint bereits done:    %d", len(sp_done))
    log.info("  Davon SharePoint pending/failed:  %d", len(sp_pending))

    if not_reimportable:
        log.warning("  Nicht reimportable (manuell prüfen):")
        for m in not_reimportable:
            log.warning("    id=%s  invoice_nr=%s  sender=%s  file_path=%s",
                        m["id"][:8], m["invoice_nr"], m["sender"], m["file_path"])

    if missing:
        log.info("  Vorschau (erste 20):")
        for m in missing[:20]:
            log.info("    %s  %-20s  %-30s  reimportable=%s",
                     m["id"][:8],
                     str(m["invoice_nr"] or "")[:20],
                     str(m["sender"] or "")[:30],
                     m["reimportable"])

    log.info("Starten mit: --apply")


def apply_repair(
    db: Session,
    *,
    all_rows: bool,
    invoice_id: str | None,
    batch_size: int,
    skip_sharepoint: bool,
) -> None:
    """Download missing files from Graph and optionally upload to SharePoint."""
    stmt = _build_query(db, all_rows=all_rows, invoice_id=invoice_id)
    rows = db.execute(stmt).scalars().all()

    client = GraphMailClient()

    total = len(rows)
    n_skipped = 0
    n_ok = 0
    n_graph_error = 0
    n_hash_mismatch = 0
    n_no_ref = 0
    errors: list[str] = []

    log.info("=== Apply: %d Rows im Scope — BatchSize=%d ===", total, batch_size)

    batch_dirty = False

    for idx, row in enumerate(rows, 1):
        row_label = f"{str(row.id)[:8]}  {str(row.invoice_nr or '')[:20]:<20}  {str(row.sender_company or row.sender_name or '')[:28]:<28}"

        # Skip already-restored
        if not _file_missing(db, row):
            log.info("[SKIP]  %s  file=already_exists", row_label)
            n_skipped += 1
            continue

        mailbox = str(row.mailbox or "").strip()
        msg_id  = str(row.message_id_o365 or "").strip()

        if not mailbox or not msg_id:
            log.warning("[SKIP]  %s  reason=no_mail_ref", row_label)
            n_no_ref += 1
            continue

        # ------------------------------------------------------------------
        # Phase 1: fetch file from Graph
        # ------------------------------------------------------------------
        try:
            attachments = client.list_attachments(mailbox, msg_id)
        except GraphMailError as exc:
            err = f"graph_error={str(exc)[:100]}"
            log.error("[ERR]   %s  %s", row_label, err)
            errors.append(f"{row.id}  {err}")
            n_graph_error += 1
            continue

        att = _match_attachment(
            attachments,
            original_filename=row.original_filename or row.source_original_filename,
            content_hash=row.content_hash,
        )
        if att is None:
            err = "graph_error=no_matching_attachment"
            log.error("[ERR]   %s  %s  att_count=%d", row_label, err, len(attachments))
            errors.append(f"{row.id}  {err}")
            n_graph_error += 1
            continue

        try:
            data = client.download_file_attachment_bytes(mailbox, msg_id, att.id)
        except GraphMailError as exc:
            err = f"graph_error=download:{str(exc)[:100]}"
            log.error("[ERR]   %s  %s", row_label, err)
            errors.append(f"{row.id}  {err}")
            n_graph_error += 1
            continue

        # Write to file_path
        target = Path(str(row.file_path or "").strip())
        if not target.name:
            err = "graph_error=file_path_empty"
            log.error("[ERR]   %s  %s", row_label, err)
            errors.append(f"{row.id}  {err}")
            n_graph_error += 1
            continue

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

        # SHA-256 verification
        actual_hash = _sha256_hex(data)
        expected_hash = str(row.content_hash or "").strip().lower()
        hash_ok = not expected_hash or actual_hash == expected_hash
        hash_tag = "" if hash_ok else "  hash_mismatch=true"
        if not hash_ok:
            log.warning("[WARN]  %s  file=restored%s  expected=%s  actual=%s",
                        row_label, hash_tag, expected_hash[:16], actual_hash[:16])
            n_hash_mismatch += 1

        # Update size_bytes if it was null/wrong
        if not row.size_bytes or row.size_bytes != len(data):
            row.size_bytes = len(data)
            batch_dirty = True

        # ------------------------------------------------------------------
        # Phase 2: SharePoint
        # ------------------------------------------------------------------
        sp_result = "skipped"
        if not skip_sharepoint:
            _mark_sharepoint_pending(row)
            batch_dirty = True
            sp_result = _upload_to_sharepoint(db, row)

        log.info("[OK]    %s  file=restored  bytes=%d  sharepoint=%s%s",
                 row_label, len(data), sp_result, hash_tag)
        n_ok += 1
        batch_dirty = True

        # ------------------------------------------------------------------
        # Batch commit
        # ------------------------------------------------------------------
        if idx % batch_size == 0 and batch_dirty:
            db.commit()
            batch_dirty = False
            log.info("--- Batch committed (%d/%d) ---", idx, total)

        # Slight throttle to avoid hammering Graph
        time.sleep(0.15)

    # Final commit
    if batch_dirty:
        db.commit()

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------
    log.info("=== Repair complete ===")
    log.info("  Total rows:        %d", total)
    log.info("  Skipped (ok):      %d", n_skipped)
    log.info("  Restored OK:       %d", n_ok)
    log.info("  Hash mismatch:     %d  (files written, manual review recommended)", n_hash_mismatch)
    log.info("  No mail ref:       %d  (no mailbox/message_id)", n_no_ref)
    log.info("  Graph errors:      %d", n_graph_error)

    if errors:
        log.warning("  Failed rows:")
        for e in errors:
            log.warning("    %s", e)

    if n_graph_error == 0 and n_no_ref == 0:
        log.info("  All reimportable rows restored successfully.")
    else:
        log.warning("  %d rows could not be restored — check log above.", n_graph_error + n_no_ref)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Repair missing invoice PDF files by re-fetching from Graph.",
    )
    parser.add_argument("--apply", action="store_true",
                        help="Actually download + write files (default: dry-run)")
    parser.add_argument("--all", action="store_true",
                        help="Process all missing files, not just 24.05–29.05 window")
    parser.add_argument("--invoice-id", metavar="UUID",
                        help="Repair a single invoice row by UUID")
    parser.add_argument("--batch-size", type=int, default=20, metavar="N",
                        help="DB commit interval (default: 20)")
    parser.add_argument("--skip-sharepoint", action="store_true",
                        help="Skip SharePoint upload step after file restore")

    args = parser.parse_args()

    with SessionLocal() as db:
        if args.apply:
            apply_repair(
                db,
                all_rows=args.all,
                invoice_id=args.invoice_id,
                batch_size=args.batch_size,
                skip_sharepoint=args.skip_sharepoint,
            )
        else:
            dry_run(db, all_rows=args.all, invoice_id=args.invoice_id)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
