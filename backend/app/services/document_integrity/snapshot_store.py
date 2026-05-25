"""Integrity scan snapshot persistence."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, desc, select
from sqlalchemy.orm import Session

from app.models.integrity_scan import IntegrityFileCache, IntegrityFinding, IntegrityScanRun
from app.services.document_integrity.types import FindingKind, ScanMode, ScanRunStatus


def start_scan_run(db: Session, *, mode: ScanMode) -> IntegrityScanRun:
    row = IntegrityScanRun(
        mode=mode.value,
        status=ScanRunStatus.running.value,
        started_at=datetime.now(UTC),
    )
    db.add(row)
    db.flush()
    return row


def finish_scan_run(
    db: Session,
    *,
    run: IntegrityScanRun,
    status: ScanRunStatus,
    files_scanned: int,
    files_hashed: int,
    findings_count: int,
    summary: dict[str, Any] | None = None,
    error_message: str | None = None,
) -> IntegrityScanRun:
    run.status = status.value
    run.finished_at = datetime.now(UTC)
    run.files_scanned = files_scanned
    run.files_hashed = files_hashed
    run.findings_count = findings_count
    run.summary_json = summary
    run.error_message = error_message
    db.flush()
    return run


def add_finding(
    db: Session,
    *,
    run_id: UUID,
    kind: FindingKind,
    severity: str = "info",
    group_id: str | None = None,
    content_hash: str | None = None,
    file_path: str | None = None,
    row_id: str | None = None,
    storage_table: str | None = None,
    payload: dict[str, Any] | None = None,
) -> IntegrityFinding:
    row = IntegrityFinding(
        run_id=run_id,
        kind=kind.value,
        severity=severity,
        group_id=group_id,
        content_hash=content_hash,
        file_path=file_path,
        row_id=row_id,
        storage_table=storage_table,
        payload_json=payload,
    )
    db.add(row)
    return row


def get_latest_run(db: Session) -> IntegrityScanRun | None:
    return db.execute(
        select(IntegrityScanRun)
        .where(IntegrityScanRun.status == ScanRunStatus.done.value)
        .order_by(desc(IntegrityScanRun.finished_at))
        .limit(1)
    ).scalar_one_or_none()


def get_running_run(db: Session) -> IntegrityScanRun | None:
    return db.execute(
        select(IntegrityScanRun)
        .where(IntegrityScanRun.status == ScanRunStatus.running.value)
        .order_by(desc(IntegrityScanRun.started_at))
        .limit(1)
    ).scalar_one_or_none()


def list_findings(
    db: Session,
    *,
    run_id: UUID,
    kind: FindingKind | None = None,
    limit: int = 500,
) -> list[IntegrityFinding]:
    stmt = select(IntegrityFinding).where(IntegrityFinding.run_id == run_id)
    if kind is not None:
        stmt = stmt.where(IntegrityFinding.kind == kind.value)
    stmt = stmt.order_by(desc(IntegrityFinding.created_at)).limit(max(1, min(limit, 2000)))
    return list(db.execute(stmt).scalars().all())


def clear_findings_for_run(db: Session, *, run_id: UUID) -> None:
    db.execute(delete(IntegrityFinding).where(IntegrityFinding.run_id == run_id))


def get_cached_hash(db: Session, *, file_path: str) -> IntegrityFileCache | None:
    return db.execute(
        select(IntegrityFileCache).where(IntegrityFileCache.file_path == file_path).limit(1)
    ).scalar_one_or_none()


def upsert_file_cache(
    db: Session,
    *,
    file_path: str,
    size_bytes: int,
    mtime_ns: int,
    content_hash: str,
) -> IntegrityFileCache:
    row = get_cached_hash(db, file_path=file_path)
    if row is None:
        row = IntegrityFileCache(file_path=file_path)
        db.add(row)
    row.size_bytes = size_bytes
    row.mtime_ns = mtime_ns
    row.content_hash = content_hash
    db.flush()
    return row
