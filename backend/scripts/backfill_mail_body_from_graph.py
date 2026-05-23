#!/usr/bin/env python3
"""Backfill full mail bodies from Microsoft Graph (direct SQL, no ORM batch conflicts)."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import text

from app.core.db import SessionLocal
from app.services.graph_mail import GraphMailClient, GraphMailError
from app.services.mail_body import graph_body_to_stage_fields


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mailbox", default="", help="Optional mailbox filter")
    parser.add_argument("--limit", type=int, default=200, help="Max rows per table (0 = no limit)")
    parser.add_argument("--sleep-ms", type=int, default=150, help="Pause between Graph calls")
    parser.add_argument("--only-empty", action="store_true", help="Only rows without body_text")
    parser.add_argument("--scope", choices=("stage", "committed", "both"), default="both")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def _limit_sql(limit: int) -> str:
    return "" if limit <= 0 else " LIMIT :limit"


def _fetch_stage_rows(db, *, mailbox: str, only_empty: bool, limit: int) -> list[tuple]:
    sql = f"""
        SELECT id, mailbox, message_id, body_preview
        FROM mail_stage_items
        WHERE deleted_at IS NULL
          AND COALESCE(message_id, '') <> ''
    """
    params: dict = {}
    if mailbox:
        sql += " AND mailbox = :mailbox"
        params["mailbox"] = mailbox
    if only_empty:
        sql += " AND (body_text IS NULL OR btrim(body_text) = '')"
    sql += " ORDER BY updated_at DESC" + _limit_sql(limit)
    if limit > 0:
        params["limit"] = limit
    return list(db.execute(text(sql), params).all())


def _fetch_committed_rows(db, *, mailbox: str, only_empty: bool, limit: int) -> list[tuple]:
    sql = f"""
        SELECT id, mailbox, message_id_o365
        FROM documents_emails
        WHERE deleted_at IS NULL
          AND COALESCE(message_id_o365, '') <> ''
    """
    params: dict = {}
    if mailbox:
        sql += " AND mailbox = :mailbox"
        params["mailbox"] = mailbox
    if only_empty:
        sql += " AND (body_text IS NULL OR btrim(body_text) = '')"
    sql += " ORDER BY updated_at DESC" + _limit_sql(limit)
    if limit > 0:
        params["limit"] = limit
    return list(db.execute(text(sql), params).all())


def _update_stage_row(db, *, item_id: UUID, fields: dict) -> int:
    result = db.execute(
        text(
            """
            UPDATE mail_stage_items
            SET body_text = :body_text,
                body_html = :body_html,
                body_content_type = :body_content_type,
                body_preview = :body_preview,
                signature_text = :signature_text,
                updated_at = now()
            WHERE id = :id
              AND deleted_at IS NULL
            """
        ),
        {"id": item_id, **fields},
    )
    return int(result.rowcount or 0)


def _update_committed_row(db, *, row_id: UUID, body_text: str | None, body_html: str | None) -> int:
    result = db.execute(
        text(
            """
            UPDATE documents_emails
            SET body_text = :body_text,
                body_html = :body_html,
                updated_at = now()
            WHERE id = :id
              AND deleted_at IS NULL
            """
        ),
        {"id": row_id, "body_text": body_text, "body_html": body_html},
    )
    return int(result.rowcount or 0)


def _backfill_stage(db, client: GraphMailClient, *, mailbox: str, limit: int, only_empty: bool, dry_run: bool, sleep_ms: int) -> dict[str, int]:
    rows = _fetch_stage_rows(db, mailbox=mailbox, only_empty=only_empty, limit=limit)
    stats = {"seen": len(rows), "updated": 0, "failed": 0, "skipped": 0, "missing": 0}
    for item_id, row_mailbox, message_id, body_preview in rows:
        try:
            body_pack = client.fetch_message_body(str(row_mailbox), str(message_id))
        except GraphMailError as exc:
            print(f"stage FAIL {item_id} graph={exc}")
            stats["failed"] += 1
            continue
        fields = graph_body_to_stage_fields(body_pack, graph_preview=body_preview)
        if dry_run:
            print(f"stage DRY {item_id} chars={len(fields.get('body_text') or '')} type={fields.get('body_content_type')}")
            stats["updated"] += 1
            continue
        try:
            affected = _update_stage_row(db, item_id=item_id, fields=fields)
            db.commit()
            if affected:
                stats["updated"] += 1
            else:
                stats["missing"] += 1
                print(f"stage SKIP {item_id} (row gone or deleted)")
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            stats["failed"] += 1
            print(f"stage FAIL {item_id} save={exc}")
        if sleep_ms > 0:
            time.sleep(sleep_ms / 1000.0)
    return stats


def _backfill_committed(db, client: GraphMailClient, *, mailbox: str, limit: int, only_empty: bool, dry_run: bool, sleep_ms: int) -> dict[str, int]:
    rows = _fetch_committed_rows(db, mailbox=mailbox, only_empty=only_empty, limit=limit)
    stats = {"seen": len(rows), "updated": 0, "failed": 0, "skipped": 0, "missing": 0}
    for row_id, row_mailbox, message_id in rows:
        try:
            body_pack = client.fetch_message_body(str(row_mailbox), str(message_id))
        except GraphMailError as exc:
            print(f"committed FAIL {row_id} graph={exc}")
            stats["failed"] += 1
            continue
        body_text = body_pack.plain_text or None
        body_html = body_pack.html if body_pack.content_type == "html" else None
        if dry_run:
            print(f"committed DRY {row_id} chars={len(body_text or '')} type={body_pack.content_type}")
            stats["updated"] += 1
            continue
        try:
            affected = _update_committed_row(db, row_id=row_id, body_text=body_text, body_html=body_html)
            db.commit()
            if affected:
                stats["updated"] += 1
            else:
                stats["missing"] += 1
                print(f"committed SKIP {row_id} (row gone or deleted)")
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            stats["failed"] += 1
            print(f"committed FAIL {row_id} save={exc}")
        if sleep_ms > 0:
            time.sleep(sleep_ms / 1000.0)
    return stats


def main() -> int:
    args = _parse_args()
    client = GraphMailClient()
    db = SessionLocal()
    try:
        if args.scope in {"stage", "both"}:
            print("stage", _backfill_stage(
                db, client, mailbox=args.mailbox.strip(), limit=args.limit,
                only_empty=args.only_empty, dry_run=args.dry_run, sleep_ms=args.sleep_ms,
            ))
        if args.scope in {"committed", "both"}:
            print("committed", _backfill_committed(
                db, client, mailbox=args.mailbox.strip(), limit=args.limit,
                only_empty=args.only_empty, dry_run=args.dry_run, sleep_ms=args.sleep_ms,
            ))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
