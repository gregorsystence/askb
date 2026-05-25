"""Document integrity API — archive duplicate/version checks (stage-independent)."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.document_invoice import DocumentInvoice
from app.models.user import User
from app.services import document_invoices_wrong
from app.services.document_integrity.integrity_scanner import build_audit_snapshot, run_scan
from app.services.document_integrity.lineage_store import link_version_pair
from app.services.document_integrity.orchestrator import evaluate_file_integrity, sha256_bytes
from app.services.document_integrity.snapshot_store import get_latest_run, get_running_run, list_findings
from app.services.document_integrity.types import FindingKind, ScanMode


router = APIRouter(prefix="/document-integrity", tags=["document-integrity"])


@router.get("/scan-status", summary="Latest integrity scan status")
def scan_status(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    running = get_running_run(db)
    latest = get_latest_run(db)
    return {
        "running": (
            {
                "id": str(running.id),
                "mode": running.mode,
                "started_at": running.started_at.isoformat() if running.started_at else None,
            }
            if running
            else None
        ),
        "latest": (
            {
                "id": str(latest.id),
                "mode": latest.mode,
                "status": latest.status,
                "finished_at": latest.finished_at.isoformat() if latest.finished_at else None,
                "files_scanned": latest.files_scanned,
                "files_hashed": latest.files_hashed,
                "findings_count": latest.findings_count,
                "summary": latest.summary_json or {},
            }
            if latest
            else None
        ),
    }


@router.post("/scan/trigger", summary="Trigger integrity scan")
def trigger_scan(
    mode: str = Query(default="delta"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    scan_mode = ScanMode.delta if mode == "delta" else ScanMode.full
    try:
        return run_scan(db, mode=scan_mode)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)[:500]) from exc


@router.get("/audit", summary="Audit snapshot from latest scan")
def audit_snapshot(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    return build_audit_snapshot(db)


@router.get("/groups", summary="Integrity groups from latest scan")
def list_groups(
    kind: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=2000),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    run = get_latest_run(db)
    if run is None:
        return {"run_id": None, "groups": []}
    finding_kind = FindingKind(kind) if kind else None
    rows = list_findings(db, run_id=run.id, kind=finding_kind, limit=limit)
    return {
        "run_id": str(run.id),
        "groups": [
            {
                "id": str(row.id),
                "kind": row.kind,
                "severity": row.severity,
                "group_id": row.group_id,
                "content_hash": row.content_hash,
                "file_path": row.file_path,
                "row_id": row.row_id,
                "storage_table": row.storage_table,
                "payload": row.payload_json or {},
            }
            for row in rows
        ],
    }


@router.get("/groups/{group_id}", summary="Findings for a group id")
def get_group_detail(
    group_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    run = get_latest_run(db)
    if run is None:
        return {"group_id": group_id, "findings": []}
    rows = list_findings(db, run_id=run.id, limit=2000)
    matched = [r for r in rows if str(r.group_id or "") == group_id]
    return {
        "group_id": group_id,
        "findings": [
            {
                "id": str(r.id),
                "kind": r.kind,
                "severity": r.severity,
                "content_hash": r.content_hash,
                "file_path": r.file_path,
                "row_id": r.row_id,
                "storage_table": r.storage_table,
                "payload": r.payload_json or {},
            }
            for r in matched
        ],
    }


@router.post("/check-hash/{content_hash}", summary="Check committed archive by hash")
def check_hash(
    content_hash: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    result = evaluate_file_integrity(db, content_hash=content_hash)
    return result.as_dict()


@router.post("/check-file", summary="Upload file and check integrity")
async def check_file(
    file: UploadFile = File(...),
    invoice_nr: str | None = Query(default=None),
    invoice_date: str | None = Query(default=None),
    sender_type: str | None = Query(default=None),
    sender_reference_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    payload = await file.read()
    if not payload:
        raise HTTPException(status_code=400, detail="empty_file")
    digest = sha256_bytes(payload)
    result = evaluate_file_integrity(
        db,
        content_hash=digest,
        sender_type=sender_type,
        sender_reference_id=sender_reference_id,
        invoice_nr=invoice_nr,
        invoice_date=invoice_date,
        filename=file.filename,
    )
    return result.as_dict()


@router.post("/invoices/{invoice_id}/link-version", summary="Link invoice as version of another")
def link_invoice_version(
    invoice_id: UUID,
    prior_invoice_id: UUID = Query(...),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    new_row = db.get(DocumentInvoice, invoice_id)
    prior_row = db.get(DocumentInvoice, prior_invoice_id)
    if new_row is None or prior_row is None:
        raise HTTPException(status_code=404, detail="invoice_not_found")
    from app.services.document_integrity.content_matcher import invoice_row_business_key

    group_id = link_version_pair(
        db,
        new_row=new_row,
        prior_row=prior_row,
        business_key=invoice_row_business_key(prior_row),
    )
    db.commit()
    return {"version_group_id": group_id, "invoice_id": str(invoice_id), "prior_invoice_id": str(prior_invoice_id)}


@router.post("/invoices/{invoice_id}/supersede", summary="Explicit supersede to wrong archive")
def supersede_invoice(
    invoice_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    row = db.get(DocumentInvoice, invoice_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="invoice_not_found")
    wrong = document_invoices_wrong.move_invoice_to_wrong(
        db,
        invoice_row=row,
        reason="manual_supersede_integrity",
        source="integrity_ui",
    )
    db.commit()
    return {"status": "superseded", "wrong_id": str(wrong.id) if wrong else None}
