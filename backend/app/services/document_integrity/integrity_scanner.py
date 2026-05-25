"""Background integrity scan: cross-check DB hashes vs filesystem."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_invoice import DocumentInvoice
from app.services import document_file_resolver as file_resolver
from app.services.document_integrity.content_matcher import (
    build_hash_group_key,
    build_version_group_key,
)
from app.services.document_integrity.filesystem_scanner import hash_file_if_needed, iter_scan_files
from app.services.document_integrity.hash_index import load_hash_index
from app.services.document_integrity.snapshot_store import (
    add_finding,
    clear_findings_for_run,
    finish_scan_run,
    get_cached_hash,
    get_latest_run,
    get_running_run,
    start_scan_run,
    upsert_file_cache,
)
from app.services.document_integrity.types import FindingKind, ScanMode, ScanRunStatus
from app.services.document_integrity.version_detector import is_correction_candidate
from app.services.invoice_file_storage import file_hash


def run_scan(db: Session, *, mode: ScanMode = ScanMode.full) -> dict[str, Any]:
    existing = get_running_run(db)
    if existing is not None:
        return {"status": "already_running", "run_id": str(existing.id)}

    run = start_scan_run(db, mode=mode)
    db.commit()
    try:
        return _execute_scan(db, run=run, mode=mode)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        run = db.get(type(run), run.id)
        if run is not None:
            finish_scan_run(
                db,
                run=run,
                status=ScanRunStatus.failed,
                files_scanned=0,
                files_hashed=0,
                findings_count=0,
                error_message=str(exc)[:2000],
            )
            db.commit()
        raise


def _execute_scan(db: Session, *, run, mode: ScanMode) -> dict[str, Any]:
    clear_findings_for_run(db, run_id=run.id)
    db_hash_index = load_hash_index(db)
    path_to_hash: dict[str, str] = {}
    hash_to_paths: dict[str, list[str]] = defaultdict(list)
    referenced_paths: set[str] = set()
    files_scanned = 0
    files_hashed = 0

    for row in db.execute(
        select(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None))
    ).scalars():
        resolved = file_resolver.resolve_invoice_file(db, row)
        if resolved.path and resolved.exists:
            referenced_paths.add(str(resolved.path.resolve()))

    scan_files = iter_scan_files(db)
    if mode == ScanMode.delta and get_latest_run(db) is not None:
        scan_files = _filter_delta(db, scan_files)

    for _root_key, path in scan_files:
        files_scanned += 1
        path_str = str(path.resolve())
        cache = get_cached_hash(db, file_path=path_str)
        cached_hash = cache.content_hash if cache else None
        cached_mtime = cache.mtime_ns if cache else None
        cached_size = cache.size_bytes if cache else None
        digest, did_hash = hash_file_if_needed(
            path,
            cached_hash=cached_hash,
            cached_mtime=cached_mtime,
            cached_size=cached_size,
        )
        if not digest:
            continue
        if did_hash:
            files_hashed += 1
            stat = path.stat()
            upsert_file_cache(
                db,
                file_path=path_str,
                size_bytes=stat.st_size,
                mtime_ns=stat.st_mtime_ns,
                content_hash=digest,
            )
        path_to_hash[path_str] = digest
        hash_to_paths[digest].append(path_str)

    findings_count = 0

    for digest, paths in hash_to_paths.items():
        if len(paths) > 1:
            add_finding(
                db,
                run_id=run.id,
                kind=FindingKind.hash_dup,
                severity="warning",
                group_id=build_hash_group_key(digest),
                content_hash=digest,
                file_path=paths[0],
                payload={"paths": paths},
            )
            findings_count += 1

        db_matches = db_hash_index.get(digest, [])
        if db_matches and paths:
            for match in db_matches:
                add_finding(
                    db,
                    run_id=run.id,
                    kind=FindingKind.hash_dup,
                    severity="info",
                    group_id=build_hash_group_key(digest),
                    content_hash=digest,
                    file_path=paths[0],
                    row_id=match.row_id,
                    storage_table=match.storage_table,
                    payload={"source": "db_file_match"},
                )
                findings_count += 1
        elif not db_matches and paths:
            for path_str in paths:
                if path_str not in referenced_paths:
                    add_finding(
                        db,
                        run_id=run.id,
                        kind=FindingKind.orphan,
                        severity="warning",
                        content_hash=digest,
                        file_path=path_str,
                        payload={"reason": "no_db_row_for_hash"},
                    )
                    findings_count += 1

    biz_groups: dict[str, list[DocumentInvoice]] = defaultdict(list)
    for row in db.execute(
        select(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None))
    ).scalars():
        key = invoice_row_business_key(row)
        if key:
            biz_groups[key].append(row)

    for biz_key, rows in biz_groups.items():
        if len(rows) < 2:
            continue
        hashes = {str(r.content_hash or "") for r in rows if r.content_hash}
        if len(hashes) <= 1:
            continue
        is_corr, reasons = is_correction_candidate(
            filename=rows[0].original_filename,
            text=rows[0].invoices_text_original,
        )
        kind = FindingKind.version_group if is_corr else FindingKind.content_dup
        add_finding(
            db,
            run_id=run.id,
            kind=kind,
            severity="warning" if kind == FindingKind.content_dup else "info",
            group_id=build_version_group_key(biz_key),
            payload={
                "business_key": biz_key,
                "row_ids": [str(r.id) for r in rows],
                "reasons": reasons,
            },
        )
        findings_count += 1

    for row in db.execute(
        select(DocumentInvoice).where(
            DocumentInvoice.deleted_at.is_(None),
            DocumentInvoice.content_hash.is_not(None),
        )
    ).scalars():
        resolved = file_resolver.resolve_invoice_file(db, row)
        if not resolved.path or not resolved.exists:
            add_finding(
                db,
                run_id=run.id,
                kind=FindingKind.missing_file,
                severity="error",
                row_id=str(row.id),
                storage_table="documents_invoices",
                content_hash=row.content_hash,
                payload={"invoice_nr": row.invoice_nr},
            )
            findings_count += 1
            continue
        if row.content_hash:
            actual = file_hash(resolved.path)
            if actual != str(row.content_hash):
                add_finding(
                    db,
                    run_id=run.id,
                    kind=FindingKind.hash_mismatch,
                    severity="error",
                    row_id=str(row.id),
                    storage_table="documents_invoices",
                    content_hash=row.content_hash,
                    file_path=str(resolved.path),
                    payload={"actual_hash": actual},
                )
                findings_count += 1

    summary = {
        "files_scanned": files_scanned,
        "files_hashed": files_hashed,
        "findings_count": findings_count,
        "hash_groups_multi_path": sum(1 for p in hash_to_paths.values() if len(p) > 1),
    }
    finish_scan_run(
        db,
        run=run,
        status=ScanRunStatus.done,
        files_scanned=files_scanned,
        files_hashed=files_hashed,
        findings_count=findings_count,
        summary=summary,
    )
    db.commit()
    return {"status": "done", "run_id": str(run.id), **summary}


def _filter_delta(db: Session, files: list[tuple[str, Path]]) -> list[tuple[str, Path]]:
    out: list[tuple[str, Path]] = []
    for root_key, path in files:
        path_str = str(path.resolve())
        cache = get_cached_hash(db, file_path=path_str)
        if cache is None:
            out.append((root_key, path))
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        if cache.mtime_ns != stat.st_mtime_ns or cache.size_bytes != stat.st_size:
            out.append((root_key, path))
    return out


def build_audit_snapshot(db: Session) -> dict[str, Any]:
    run = get_latest_run(db)
    if run is None:
        return {"run": None, "findings": [], "summary": {}}
    from app.services.document_integrity.snapshot_store import list_findings

    findings = list_findings(db, run_id=run.id, limit=2000)
    grouped: dict[str, list[dict]] = defaultdict(list)
    for f in findings:
        grouped[f.kind].append(
            {
                "id": str(f.id),
                "kind": f.kind,
                "severity": f.severity,
                "group_id": f.group_id,
                "content_hash": f.content_hash,
                "file_path": f.file_path,
                "row_id": f.row_id,
                "storage_table": f.storage_table,
                "payload": f.payload_json or {},
            }
        )
    return {
        "run": {
            "id": str(run.id),
            "mode": run.mode,
            "status": run.status,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "files_scanned": run.files_scanned,
            "files_hashed": run.files_hashed,
            "findings_count": run.findings_count,
            "summary": run.summary_json or {},
        },
        "findings_by_kind": dict(grouped),
        "summary": run.summary_json or {},
    }
