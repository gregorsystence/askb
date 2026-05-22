"""SharePoint import job orchestration and candidate workflow.

Variante B (multi-page in documents): commit creates one Document row per page
with document_group_id, page_index, page_count. Merging of pages is manual via
the review board. contractor_document_requirements are upserted on commit.
"""
from __future__ import annotations

import json
import re
import unicodedata
import uuid
from hashlib import sha256
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models._base import (
    DocumentSource,
    DocumentStatus,
    ImportBatchStatus,
    ImportKind,
    OwnerKind,
    ReviewStatus,
)
from app.models.contractor import Contractor, ContractorDocumentRequirement
from app.models.document import Document, DocumentType
from app.models.import_batch import ImportBatch, ImportItem
from app.services.ingestion_sources import (
    IngestionFile,
    IngestionFolder,
    get_ingestion_source,
)
from app.services.classification_read_pdf import read_pdf_for_classification
from app.services.doc_type_registry import is_subscheine_code, normalize_doc_type_code, resolve_storage_data_table
from app.services.matchers.route import evaluate_for_doctype
from app.services.matchers.types import InputContext
from app.services.text_extraction import (
    ExtractedMetadata,
    extract_metadata,
    extract_text_from_pdf_bytes,
    translate_to_german,
)


_PL_MAP = str.maketrans({
    "\u0105": "a", "\u0107": "c", "\u0119": "e", "\u0142": "l", "\u0144": "n",
    "\u00f3": "o", "\u015b": "s", "\u017a": "z", "\u017c": "z",
    "\u0104": "A", "\u0106": "C", "\u0118": "E", "\u0141": "L", "\u0143": "N",
    "\u00d3": "O", "\u015a": "S", "\u0179": "Z", "\u017b": "Z",
})


def _ascii_fold(value: str) -> str:
    s = (value or "").translate(_PL_MAP)
    s = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in s if not unicodedata.combining(ch))


settings = get_settings()

REQUIRED_CODES = [
    "forklift_license",
    "lift_platform_license",
    "welder_pass",
    "first_aid_certificate",
    "a1",
    "insurance",
]

JOB_STEPS = ("scan", "extract", "review", "commit")
MAX_STAGE_EVENTS = 200

def _committed_sharepoint_ids(db: Session, contractor_uuid: UUID) -> set[str]:
    rows = db.execute(
        select(Document.sharepoint_item_id).where(
            Document.owner_kind == OwnerKind.contractor.value,
            Document.owner_id == contractor_uuid,
            Document.deleted_at.is_(None),
            Document.sharepoint_item_id.is_not(None),
        )
    ).scalars().all()
    return {str(r) for r in rows if r}


def _enrich_pdf_inventory(
    db: Session,
    cid: UUID | None,
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    committed: set[str] = set()
    if cid:
        committed = _committed_sharepoint_ids(db, cid)
    out: list[dict[str, Any]] = []
    for x in items:
        sid = str(x.get("id") or "")
        name = str(x.get("name") or "")
        syn = "committed" if sid and sid in committed else "new"
        out.append({"id": sid, "name": name, "sync": syn})
    return out


def _pdf_items_from_files(files: list[Any]) -> list[dict[str, str]]:
    def _item_id(x: Any) -> str:
        return str(getattr(x, "item_id", None) or getattr(x, "id", "") or "")

    return [
        {"id": _item_id(f), "name": str(getattr(f, "name", "") or "")}
        for f in files
        if str(getattr(f, "name", "")).lower().endswith(".pdf")
        and "vertrag" not in str(getattr(f, "name", "")).lower()
    ]


def _now() -> datetime:
    return datetime.now(tz=UTC)


def _normalize(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", _ascii_fold(value).strip().lower())
    return cleaned.strip("_")


def _normalize_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", _ascii_fold(value).strip().lower())


def _tokenize_name(value: str) -> list[str]:
    folded = _ascii_fold(value).lower()
    return [t for t in re.split(r"[^a-z0-9]+", folded) if t and len(t) >= 2]


def _match_score(folder_name: str, contractor: Contractor) -> float:
    """Score how well a SharePoint folder name matches a contractor.

    1.00  same normalized key
    0.85  all tokens of the smaller side appear in the bigger side
    0.65  at least 2 common tokens
    0.30  at least 1 common token
    0.0   else
    """
    folder_key = _normalize_key(folder_name)
    contractor_combos = [
        contractor.contractor_name or "",
        contractor.contractor_first_name or "",
        f"{contractor.contractor_name or ''} {contractor.contractor_first_name or ''}",
        f"{contractor.contractor_first_name or ''} {contractor.contractor_name or ''}",
        contractor.contractor_name_normalized or "",
    ]
    if any(_normalize_key(c) == folder_key and folder_key for c in contractor_combos):
        return 1.0

    folder_tokens = set(_tokenize_name(folder_name))
    contractor_tokens: set[str] = set()
    for c in contractor_combos:
        contractor_tokens.update(_tokenize_name(c))
    if not folder_tokens or not contractor_tokens:
        return 0.0

    common = folder_tokens & contractor_tokens
    if not common:
        return 0.0
    smaller = folder_tokens if len(folder_tokens) <= len(contractor_tokens) else contractor_tokens
    if smaller and smaller.issubset(folder_tokens | contractor_tokens) and len(common) == len(smaller):
        return 0.85
    if len(common) >= 2:
        return 0.65
    return 0.30


def _load_state(batch: ImportBatch) -> dict[str, Any]:
    if not batch.notes:
        return {}
    try:
        return json.loads(batch.notes)
    except json.JSONDecodeError:
        return {}


def _save_state(batch: ImportBatch, state: dict[str, Any]) -> None:
    batch.notes = json.dumps(state, ensure_ascii=True)


def _storage_root() -> Path:
    root = Path(settings.documents_storage_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _tmp_root() -> Path:
    root = _storage_root().parent / "tmp" / "import-jobs"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _build_target_filename(
    doc_date: date | None,
    doc_name: str,
    contractor_name: str,
    page_index: int | None = None,
    page_count: int | None = None,
) -> str:
    prefix = (doc_date or date.today()).strftime("%Y-%m-%d")
    middle = _normalize(doc_name) or "schein"
    contractor = _normalize(contractor_name) or "contractor"
    base = f"{prefix}_{middle}_{contractor}"
    if page_count and page_count > 1:
        base = f"{base}_p{(page_index or 0) + 1}_of_{page_count}"
    return f"{base}.pdf"


def _current_contractor(state: dict[str, Any]) -> dict[str, Any] | None:
    contractors = state.get("queue") or []
    idx = int(state.get("current_contractor_index") or 0)
    if idx < 0 or idx >= len(contractors):
        return None
    return contractors[idx]


def _append_stage_event(
    state: dict[str, Any],
    *,
    contractor_name: str,
    stage: str,
    message: str,
    file_name: str | None = None,
    is_error: bool = False,
) -> None:
    events = list(state.get("file_stage_events") or [])
    events.append(
        {
            "timestamp": _now().isoformat(),
            "contractor_name": contractor_name,
            "file_name": file_name,
            "stage": stage,
            "message": message,
            "is_error": is_error,
        }
    )
    if len(events) > MAX_STAGE_EVENTS:
        events = events[-MAX_STAGE_EVENTS:]
    state["file_stage_events"] = events


def _set_current_file_stage(
    state: dict[str, Any],
    *,
    contractor_name: str,
    file_name: str,
    stage: str,
    message: str,
    temp_path: str | None = None,
    extracted_preview: dict[str, Any] | None = None,
) -> None:
    ts = _now().isoformat()
    state["current_file_stage"] = stage
    state["current_file_name"] = file_name
    state["current_file_message"] = message
    state["last_state_updated_at"] = ts
    state["current_file_stage_started_at"] = ts
    if temp_path is not None:
        state["current_file_temp_path"] = temp_path
    if extracted_preview is not None:
        state["current_file_extracted_preview"] = extracted_preview
    _append_stage_event(
        state,
        contractor_name=contractor_name,
        stage=stage,
        message=message,
        file_name=file_name,
    )


def _temp_file_path(batch_id: UUID, contractor_name: str, source_filename: str) -> Path:
    contractor_dir = _normalize(contractor_name) or "contractor"
    safe_name = _normalize(source_filename) or "document"
    return _tmp_root() / str(batch_id) / contractor_dir / f"{safe_name}.pdf"


def _set_queue_contractor_status(
    state: dict[str, Any],
    index: int,
    status: str,
) -> None:
    queue = list(state.get("queue") or [])
    if 0 <= index < len(queue):
        queue[index] = {**queue[index], "status": status}
        state["queue"] = queue


def _load_active_contractors(db: Session) -> tuple[list[Contractor], dict[str, Contractor]]:
    contractors = db.execute(
        select(Contractor).where(Contractor.deleted_at.is_(None))
    ).scalars().all()
    by_key: dict[str, Contractor] = {}
    for contractor in contractors:
        candidates = [
            contractor.contractor_name_normalized,
            contractor.contractor_name,
            contractor.contractor_first_name or "",
            f"{contractor.contractor_name} {contractor.contractor_first_name or ''}".strip(),
            f"{contractor.contractor_first_name or ''} {contractor.contractor_name}".strip(),
        ]
        for candidate in candidates:
            key = _normalize_key(candidate)
            if key and key not in by_key:
                by_key[key] = contractor
    return contractors, by_key


def _match_candidates(
    folder_name: str,
    contractors: list[Contractor],
    limit: int = 3,
) -> list[dict[str, Any]]:
    best_by_id: dict[str, tuple[float, Contractor]] = {}
    for c in contractors:
        score = _match_score(folder_name, c)
        if score <= 0:
            continue
        key = str(c.id)
        prev = best_by_id.get(key)
        if prev is None or score > prev[0]:
            best_by_id[key] = (score, c)
    scored = sorted(best_by_id.values(), key=lambda x: x[0], reverse=True)
    out: list[dict[str, Any]] = []
    for score, c in scored[:limit]:
        out.append(
            {
                "id": str(c.id),
                "name": f"{c.contractor_name} {c.contractor_first_name or ''}".strip(),
                "score": round(score, 3),
            }
        )
    return out


def _classify_preview_contractors(
    db: Session,
    preview_contractors: list[dict[str, Any]],
    contractor_by_key: dict[str, Contractor],
    all_contractors: list[Contractor] | None = None,
    manual_matches: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    queue: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []
    empty: list[dict[str, Any]] = []
    contractor_by_id: dict[str, Contractor] = {str(c.id): c for c in (all_contractors or [])}
    manual_matches = manual_matches or {}

    for row in preview_contractors:
        folder_name = row["name"]
        pdf_items_raw = list(row.get("pdf_items_raw") or [])
        base = {
            "name": folder_name,
            "item_id": row["item_id"],
            "drive_id": row["drive_id"],
            "pdf_count": int(row.get("pdf_count") or 0),
            "pdf_files": list(row.get("pdf_files") or []),
            "pdf_items_raw": pdf_items_raw,
        }

        match: Contractor | None = None
        match_source = "exact"

        manual_target_id = manual_matches.get(folder_name)
        if manual_target_id and manual_target_id in contractor_by_id:
            match = contractor_by_id[manual_target_id]
            match_source = "manual"

        if not match:
            match = contractor_by_key.get(_normalize_key(folder_name))

        score = 0.0
        candidates: list[dict[str, Any]] = []
        if not match and all_contractors:
            candidates = _match_candidates(folder_name, all_contractors, limit=3)
            if candidates and candidates[0]["score"] >= 0.85:
                match = contractor_by_id.get(candidates[0]["id"])
                score = candidates[0]["score"]
                match_source = "token"

        enrich_cid = match.id if match else None

        if not match:
            unmatched.append(
                {
                    **base,
                    "match_candidates": candidates,
                    "pdf_inventory": _enrich_pdf_inventory(db, enrich_cid, pdf_items_raw),
                }
            )
            continue
        if base["pdf_count"] <= 0:
            empty.append(
                {**base, "pdf_inventory": _enrich_pdf_inventory(db, enrich_cid, pdf_items_raw)},
            )
            continue
        queue.append(
            {
                **base,
                "matched_contractor_id": str(match.id),
                "matched_contractor_name": match.contractor_name,
                "match_source": match_source,
                "match_score": score or (1.0 if match_source != "token" else 0.85),
                "pdf_inventory": _enrich_pdf_inventory(db, match.id, pdf_items_raw),
            }
        )
    return queue, unmatched, empty


def resolve_sharepoint_url(sharepoint_url: str | None) -> str:
    url = (sharepoint_url or "").strip()
    if url:
        return url
    fallback = (settings.sharepoint_import_default_url or "").strip()
    if fallback:
        return fallback
    raise ValueError("No SharePoint URL configured")


def get_directory_preview(
    db: Session,
    sharepoint_url: str | None,
    manual_matches: dict[str, str] | None = None,
) -> dict[str, Any]:
    url = resolve_sharepoint_url(sharepoint_url)
    source = get_ingestion_source()
    root_item = source.resolve_root(url)
    drive_id = root_item.drive_id

    children = source.list_top_level_folders(root_item)
    contractors: list[dict[str, Any]] = []
    for c in children:
        files = source.list_files_recursive(
            IngestionFolder(item_id=c.item_id, drive_id=drive_id, name=c.name),
        )
        pdf_items_raw = _pdf_items_from_files(files)
        pdf_files = sorted([p["name"] for p in pdf_items_raw])
        contractors.append(
            {
                "name": c.name,
                "item_id": c.item_id,
                "drive_id": drive_id,
                "pdf_count": len(pdf_files),
                "pdf_files": pdf_files,
                "pdf_items_raw": pdf_items_raw,
            }
        )
    all_contractors, contractor_by_key = _load_active_contractors(db)
    queue, unmatched, empty = _classify_preview_contractors(
        db,
        contractors,
        contractor_by_key,
        all_contractors=all_contractors,
        manual_matches=manual_matches,
    )

    contractors_with_flags: list[dict[str, Any]] = []
    queue_by_name = {row["name"]: row for row in queue}
    unmatched_by_name = {row["name"]: row for row in unmatched}
    for row in contractors:
        name = row["name"]
        in_queue = name in queue_by_name
        in_unmatched = name in unmatched_by_name
        queue_row = queue_by_name.get(name)
        unmatched_row = unmatched_by_name.get(name)
        queued_inv = (queue_row or {}).get("pdf_inventory") or []
        unmatched_inv = (unmatched_row or {}).get("pdf_inventory") or []
        empty_inv = (
            _enrich_pdf_inventory(db, None, row.get("pdf_items_raw") or [])
            if not in_queue and not in_unmatched
            else []
        )
        contractors_with_flags.append(
            {
                **row,
                "matched": in_queue,
                "matched_contractor_id": queue_row.get("matched_contractor_id") if queue_row else None,
                "matched_contractor_name": queue_row.get("matched_contractor_name") if queue_row else None,
                "match_source": queue_row.get("match_source") if queue_row else None,
                "match_score": queue_row.get("match_score") if queue_row else None,
                "match_candidates": unmatched_row.get("match_candidates") if unmatched_row else None,
                "pdf_inventory": queued_inv if in_queue else (unmatched_inv if in_unmatched else empty_inv),
                "excluded_reason": (
                    "unmatched"
                    if in_unmatched
                    else ("empty" if not in_queue else None)
                ),
                "in_queue": in_queue,
            },
        )

    return {
        "ok": True,
        "sharepoint_url": url,
        "root_item_id": root_item.item_id,
        "drive_id": drive_id,
        "contractor_count": len(contractors_with_flags),
        "queue_count": len(queue),
        "excluded_unmatched_count": len(unmatched),
        "excluded_empty_count": len(empty),
        "contractors": contractors_with_flags,
        "queue": queue,
        "excluded_unmatched": unmatched,
        "excluded_empty": empty,
    }


def create_import_job(db: Session, user_id: UUID, sharepoint_url: str | None) -> ImportBatch:
    preview = get_directory_preview(db, sharepoint_url)
    url = preview["sharepoint_url"]
    queue = preview["queue"]
    excluded_unmatched = preview.get("excluded_unmatched", [])
    root_item_id = preview["root_item_id"]
    drive_id = preview["drive_id"]

    batch = ImportBatch(
        kind=ImportKind.sharepoint.value,
        source_label=url,
        started_by=user_id,
        started_at=_now(),
        status=ImportBatchStatus.previewing.value,
    )
    state = {
        "sharepoint_url": url,
        "root_item_id": root_item_id,
        "root_drive_id": drive_id,
        "queue": [
            {
                "name": row["name"],
                "item_id": row["item_id"],
                "drive_id": row["drive_id"],
                "pdf_count": row["pdf_count"],
                "pdf_files": row.get("pdf_files") or [],
                "pdf_inventory": list(row.get("pdf_inventory") or []),
                "matched_contractor_id": row.get("matched_contractor_id"),
                "matched_contractor_name": row.get("matched_contractor_name"),
                "status": "idle",
            }
            for row in queue
        ],
        "excluded_unmatched": [
            {
                "name": row["name"],
                "item_id": row.get("item_id"),
                "drive_id": row.get("drive_id"),
                "pdf_count": int(row.get("pdf_count") or 0),
                "pdf_files": list(row.get("pdf_files") or []),
                "pdf_inventory": list(row.get("pdf_inventory") or []),
                "match_candidates": list(row.get("match_candidates") or []),
            }
            for row in excluded_unmatched
        ],
        "excluded_unmatched_count": preview["excluded_unmatched_count"],
        "excluded_empty_count": preview["excluded_empty_count"],
        "manual_matches": {},
        "current_contractor_index": 0,
        "current_step": "scan",
        "completed_contractors": 0,
        "file_stage_events": [],
        "message": f"Import queue created ({len(queue)} matched contractor folders)",
    }
    if not queue:
        state["current_step"] = "done"
        state["message"] = "No matched contractor folders with PDFs found"
        batch.status = ImportBatchStatus.confirmed.value
        batch.finished_at = _now()
    _save_state(batch, state)
    db.add(batch)
    db.commit()
    db.refresh(batch)
    return batch


def get_job_state(db: Session, batch_id: UUID) -> tuple[ImportBatch, dict[str, Any]]:
    batch = db.get(ImportBatch, batch_id)
    if not batch:
        raise ValueError("Import job not found")
    state = _load_state(batch)
    return batch, state


def _scan_step(db: Session, state: dict[str, Any]) -> dict[str, Any]:
    contractor = _current_contractor(state)
    if not contractor:
        state["current_step"] = "done"
        state["message"] = "No contractors in queue"
        return state

    source = get_ingestion_source()
    drive_id = contractor["drive_id"]
    folder_id = contractor["item_id"]
    files = source.list_files_recursive(
        IngestionFolder(item_id=folder_id, drive_id=drive_id, name=contractor["name"]),
    )
    pdfs = [
        {
            "id": f.item_id,
            "name": f.name,
            "drive_id": drive_id,
            "web_url": f.web_url,
            "size": f.size,
        }
        for f in files
        if f.name.lower().endswith(".pdf")
        and "vertrag" not in f.name.lower()
    ]
    skip_committed = bool(state.get("_skip_committed_this_run"))
    mc = contractor.get("matched_contractor_id")
    if skip_committed and mc:
        try:
            cid_uuid = UUID(str(mc))
            committed = _committed_sharepoint_ids(db, cid_uuid)
            before_ct = len(pdfs)
            pdfs = [p for p in pdfs if str(p["id"]) not in committed]
            skipped_n = before_ct - len(pdfs)
            if skipped_n:
                _append_stage_event(
                    state,
                    contractor_name=contractor["name"],
                    stage="skip_already_committed",
                    message=(
                        f"Skipped {skipped_n} PDF(s) already linked in database "
                        "(option: skip bereits importierte Dateien aktiv)"
                    ),
                )
        except (ValueError, TypeError):
            pass
    state["current_files"] = pdfs
    state["current_file_index"] = 0
    state["processed_files"] = 0
    state["failed_files"] = 0
    state["remaining_files"] = len(pdfs)
    ts = _now().isoformat()
    state["current_file_stage"] = "queued"
    state["current_file_name"] = pdfs[0]["name"] if pdfs else None
    state["current_file_message"] = "Files queued for batch extraction"
    state["current_file_temp_path"] = None
    state["current_file_extracted_preview"] = None
    state["last_state_updated_at"] = ts
    state["current_file_stage_started_at"] = ts
    state["current_step"] = "extract"
    state["message"] = f"{len(pdfs)} PDF files queued for {contractor['name']}"
    idx = int(state.get("current_contractor_index") or 0)
    _set_queue_contractor_status(state, idx, "extracting")
    _append_stage_event(
        state,
        contractor_name=contractor["name"],
        stage="scan",
        message=state["message"],
    )
    return state


def _process_single_file(
    db: Session,
    batch: ImportBatch,
    state: dict[str, Any],
    contractor: dict[str, Any],
    file: dict[str, Any],
    existing_flat: set[str],
) -> None:
    contractor_name = contractor["name"]
    matched_contractor_id = contractor.get("matched_contractor_id")
    file_name = file["name"]
    source = get_ingestion_source()

    if file["id"] in existing_flat:
        _append_stage_event(
            state,
            contractor_name=contractor_name,
            stage="skip_existing",
            message="Candidate already exists in this batch, skipping file",
            file_name=file_name,
        )
        return

    try:
        _set_current_file_stage(
            state,
            contractor_name=contractor_name,
            file_name=file_name,
            stage="download_source",
            message=f"Downloading source file {file_name}",
        )
        pdf_bytes = source.download_file(file["drive_id"], file["id"])

        temp_target = _temp_file_path(batch.id, contractor_name, file_name)
        temp_target.parent.mkdir(parents=True, exist_ok=True)
        _set_current_file_stage(
            state,
            contractor_name=contractor_name,
            file_name=file_name,
            stage="write_temp_copy",
            message=f"Writing temp copy {temp_target.name}",
            temp_path=str(temp_target),
        )
        temp_target.write_bytes(pdf_bytes)

        _set_current_file_stage(
            state,
            contractor_name=contractor_name,
            file_name=file_name,
            stage="pdf_read",
            message="Reading PDF text layer (vision only when empty)",
            temp_path=str(temp_target),
        )
        pdf_read = read_pdf_for_classification(
            pdf_bytes=temp_target.read_bytes(),
            filename=file_name,
            contractor_hint=contractor_name,
        )
        if pdf_read.vision_used and pdf_read.vision_used_fallback:
            _append_stage_event(
                state,
                contractor_name=contractor_name,
                stage="vision_failed_using_text_fallback",
                message=pdf_read.vision_error or "Vision OCR failed, used pypdf text extraction",
                file_name=file_name,
                is_error=False,
            )
        if pdf_read.vision_metadata is not None:
            extracted = pdf_read.vision_metadata
        else:
            # Phase B: subscheine classification via evaluate_for_doctype (text-first).
            route_decision = evaluate_for_doctype(
                InputContext(
                    doc_type_code="other_proof",
                    text_original=pdf_read.text_original,
                    text_german=pdf_read.text_german,
                    attachment_filename=file_name,
                )
            )
            cert_type = route_decision.accepted_fields.get("cert_type")
            if cert_type:
                extracted = ExtractedMetadata(
                    document_type_code=normalize_doc_type_code(str(cert_type)),
                    confidence=0.85,
                )
            else:
                extracted = extract_metadata(
                    text=pdf_read.text_german or pdf_read.text_original,
                    filename=file_name,
                    contractor_hint=contractor_name,
                )
        doc_type_code = normalize_doc_type_code(getattr(extracted, "document_type_code", None))
        # SharePoint-Scheineimport: immer Subscheine-Matcher laufen lassen (auch bei other/leer).
        route_code = doc_type_code if is_subscheine_code(doc_type_code) else "other_proof"
        schein_decision = evaluate_for_doctype(
            InputContext(
                doc_type_code=route_code,
                text_original=pdf_read.text_original,
                text_german=pdf_read.text_german,
                attachment_filename=file_name,
            )
        )
        if schein_decision.accepted_fields.get("cert_type"):
            extracted.document_type_code = normalize_doc_type_code(
                str(schein_decision.accepted_fields["cert_type"])
            )
        elif doc_type_code:
            extracted.document_type_code = doc_type_code
        issue_date = schein_decision.accepted_fields.get("issue_date")
        expiry_date = schein_decision.accepted_fields.get("expiry_date")
        from app.services.matchers.subscheine_bool import CERT_TYPES_NO_EXPIRY

        if str(schein_decision.accepted_fields.get("cert_type") or "") in CERT_TYPES_NO_EXPIRY:
            expiry_date = None
        schein_number = schein_decision.accepted_fields.get("schein_number")
        if issue_date and not extracted.issue_date:
            try:
                extracted.issue_date = date.fromisoformat(str(issue_date))
            except ValueError:
                pass
        if expiry_date and not extracted.expiry_date:
            try:
                extracted.expiry_date = date.fromisoformat(str(expiry_date))
            except ValueError:
                pass
        if schein_number and not extracted.schein_number:
            extracted.schein_number = schein_number
        if schein_decision.accepted_fields.get("cert_type") and "unresolved_document_type" in (extracted.flags or []):
            extracted.flags = [f for f in (extracted.flags or []) if f != "unresolved_document_type"]
        text = pdf_read.text_german or pdf_read.text_original
        translation = pdf_read.text_german if pdf_read.text_german else None
        derived_contact_payload = pdf_read.derived_contact or None
        derived_flags = list(pdf_read.derived_contact_flags or [])

        preview_payload = {
            "document_type_code": extracted.document_type_code,
            "issue_date": extracted.issue_date.isoformat() if extracted.issue_date else None,
            "expiry_date": extracted.expiry_date.isoformat() if extracted.expiry_date else None,
            "schein_number": extracted.schein_number,
            "confidence": extracted.confidence,
            "flags": extracted.flags,
        }

        _set_current_file_stage(
            state,
            contractor_name=contractor_name,
            file_name=file_name,
            stage="auto_match_contract_fields",
            message="Auto-matching extracted fields",
            temp_path=str(temp_target),
            extracted_preview=preview_payload,
        )

        status_value = ReviewStatus.classified.value
        if (
            extracted.confidence >= 0.92
            and extracted.document_type_code
            and extracted.expiry_date
            and "unresolved_document_type" not in extracted.flags
        ):
            status_value = ReviewStatus.validated.value

        item = ImportItem(
            batch_id=batch.id,
            raw_payload={
                "contractor_name": contractor_name,
                "contractor_id": matched_contractor_id,
                "sharepoint_item_id": file["id"],
                "drive_id": file["drive_id"],
                "original_filename": file_name,
                "web_url": file.get("web_url"),
                "temp_file_path": str(temp_target),
                "ocr_text": (text or "")[:12000],
                "translation_text_de": translation,
                "page_group_id": None,
                "page_index": None,
            },
            extracted={
                "document_type_code": extracted.document_type_code,
                "issue_date": extracted.issue_date.isoformat() if extracted.issue_date else None,
                "expiry_date": extracted.expiry_date.isoformat() if extracted.expiry_date else None,
                "schein_number": extracted.schein_number,
                "contractor_hint": extracted.contractor_hint,
                "confidence": extracted.confidence,
                "alternatives": extracted.alternatives,
                "flags": extracted.flags,
                "text_preview": extracted.text_preview,
                "derived_contact": derived_contact_payload,
                "derived_contact_flags": derived_flags,
            },
            review_status=status_value,
            conflict_reason=", ".join(extracted.flags) if extracted.flags else None,
        )
        db.add(item)
        db.flush()
        existing_flat.add(file["id"])
        state["processed_files"] = int(state.get("processed_files") or 0) + 1
        _set_current_file_stage(
            state,
            contractor_name=contractor_name,
            file_name=file_name,
            stage="ready_for_review",
            message="File processed and candidate created",
            temp_path=str(temp_target),
            extracted_preview=preview_payload,
        )
    except Exception as exc:
        state["failed_files"] = int(state.get("failed_files") or 0) + 1
        _append_stage_event(
            state,
            contractor_name=contractor_name,
            stage="processing_error",
            message=str(exc),
            file_name=file_name,
            is_error=True,
        )
        state["current_file_stage"] = "failed"
        state["current_file_name"] = file_name
        state["current_file_message"] = f"Processing failed: {exc}"


def _extract_step(db: Session, batch: ImportBatch, state: dict[str, Any]) -> dict[str, Any]:
    """Batch extract: process ALL pdf files for the current contractor in one call.

    Stage events are emitted per file so the frontend can poll live status while
    the loop is in progress.
    """
    contractor = _current_contractor(state)
    if not contractor:
        state["current_step"] = "done"
        return state

    files = state.get("current_files") or []
    contractor_name = contractor["name"]
    state["extraction_started_at"] = _now().isoformat()
    state["current_batch_total_files"] = len(files)

    existing_item_ids = list(
        db.execute(
            select(ImportItem.raw_payload).where(ImportItem.batch_id == batch.id)
        ).scalars()
    )
    existing_flat: set[str] = set()
    for payload in existing_item_ids:
        if isinstance(payload, dict) and payload.get("sharepoint_item_id"):
            existing_flat.add(payload["sharepoint_item_id"])

    for idx, file in enumerate(files):
        state["current_file_index"] = idx
        state["remaining_files"] = max(0, len(files) - idx)
        _process_single_file(db, batch, state, contractor, file, existing_flat)
        _save_state(batch, state)
        db.commit()

    state["current_file_index"] = len(files)
    state["remaining_files"] = 0
    state["current_step"] = "review"
    state["current_file_stage"] = "ready_for_review"
    state["message"] = (
        f"Extraction completed for {contractor_name}: "
        f"{int(state.get('processed_files') or 0)} processed, "
        f"{int(state.get('failed_files') or 0)} failed"
    )
    queue_idx = int(state.get("current_contractor_index") or 0)
    _set_queue_contractor_status(state, queue_idx, "reviewing")
    return state


def _review_step(db: Session, batch: ImportBatch, state: dict[str, Any]) -> dict[str, Any]:
    contractor = _current_contractor(state)
    if not contractor:
        state["current_step"] = "done"
        return state
    contractor_name = contractor["name"]

    unresolved = db.execute(
        select(func.count(ImportItem.id))
        .where(ImportItem.batch_id == batch.id)
        .where(ImportItem.raw_payload["contractor_name"].astext == contractor_name)
        .where(
            ImportItem.review_status.notin_(
                [ReviewStatus.validated.value, ReviewStatus.rejected.value]
            )
        )
    ).scalar_one()
    state["review_unresolved_count"] = int(unresolved or 0)
    state["current_step"] = "commit"
    if unresolved > 0:
        state["message"] = (
            f"{unresolved} candidates still open for {contractor_name}. "
            "Commit is allowed; open candidates will be auto-rejected."
        )
    else:
        state["message"] = f"All candidates reviewed for {contractor_name}, ready to commit"
    queue_idx = int(state.get("current_contractor_index") or 0)
    _set_queue_contractor_status(state, queue_idx, "committing")
    return state


def _auto_reject_unresolved_candidates(
    db: Session,
    batch_id: UUID,
    contractor_name: str,
) -> int:
    rows = db.execute(
        select(ImportItem)
        .where(ImportItem.batch_id == batch_id)
        .where(ImportItem.raw_payload["contractor_name"].astext == contractor_name)
        .where(
            ImportItem.review_status.notin_(
                [ReviewStatus.validated.value, ReviewStatus.rejected.value]
            )
        )
    ).scalars().all()
    for item in rows:
        item.review_status = ReviewStatus.rejected.value
        if not item.conflict_reason:
            item.conflict_reason = "auto_rejected_on_commit"
    return len(rows)


def _resolve_contractor(db: Session, hint: str) -> Contractor | None:
    if not hint:
        return None
    key = _normalize_key(hint)
    contractors = db.execute(
        select(Contractor).where(Contractor.deleted_at.is_(None))
    ).scalars().all()
    for contractor in contractors:
        cand = contractor.contractor_name_normalized or contractor.contractor_name
        if _normalize_key(cand) == key:
            return contractor
    return None


def _resolve_contractor_for_item(
    db: Session,
    contractor_name: str,
    raw_payload: dict[str, Any],
) -> Contractor | None:
    contractor_id = raw_payload.get("contractor_id")
    if contractor_id:
        try:
            contractor = db.get(Contractor, UUID(str(contractor_id)))
            if contractor and contractor.deleted_at is None:
                return contractor
        except (ValueError, TypeError):
            pass
    return _resolve_contractor(db, contractor_name)


def _resolve_document_type(db: Session, code: str | None) -> DocumentType | None:
    if not code:
        return None
    return db.execute(
        select(DocumentType).where(DocumentType.code == code)
    ).scalar_one_or_none()


def _upsert_requirement(
    db: Session,
    contractor_id: UUID,
    document_type_id: UUID,
    expiry_date: date | None,
    is_mandatory_default: bool,
) -> None:
    """Upsert contractor_document_requirements by (contractor_id, document_type_id).

    If a row does not exist yet: create with is_mandatory = is_mandatory_default,
    expiry_date = today fallback when not extracted (since column is NOT NULL).
    If a row exists: only update expiry_date if we have a concrete value.
    """
    fallback_expiry = expiry_date or date.today()
    stmt = pg_insert(ContractorDocumentRequirement).values(
        contractor_id=contractor_id,
        document_type_id=document_type_id,
        is_mandatory=bool(is_mandatory_default),
        expiry_date=fallback_expiry,
    )
    if expiry_date:
        stmt = stmt.on_conflict_do_update(
            constraint="uq_contractor_document_requirements",
            set_={"expiry_date": expiry_date},
        )
    else:
        stmt = stmt.on_conflict_do_nothing(
            constraint="uq_contractor_document_requirements",
        )
    db.execute(stmt)


def _build_page_groups(items: list[ImportItem]) -> list[list[ImportItem]]:
    """Group import items by raw_payload.page_group_id; ungrouped items are own group."""
    grouped: dict[str, list[ImportItem]] = {}
    solitary: list[list[ImportItem]] = []
    for item in items:
        raw = item.raw_payload or {}
        gid = raw.get("page_group_id")
        if gid:
            grouped.setdefault(str(gid), []).append(item)
        else:
            solitary.append([item])
    out: list[list[ImportItem]] = []
    for gid, group in grouped.items():
        group.sort(key=lambda i: (i.raw_payload or {}).get("page_index") or 0)
        out.append(group)
    out.extend(solitary)
    return out


def commit_candidates_for_contractor(
    db: Session,
    batch: ImportBatch,
    contractor_name: str,
) -> int:
    """Commit validated candidates: write documents (Variante B) + requirements upsert."""
    source = get_ingestion_source()
    rows = db.execute(
        select(ImportItem)
        .where(ImportItem.batch_id == batch.id)
        .where(ImportItem.raw_payload["contractor_name"].astext == contractor_name)
        .where(ImportItem.review_status == ReviewStatus.validated.value)
    ).scalars().all()
    if not rows:
        return 0

    contractor = _resolve_contractor(db, contractor_name)
    if not contractor:
        row_contractor = rows[0].raw_payload if rows else {}
        contractor = _resolve_contractor_for_item(db, contractor_name, row_contractor or {})
        if not contractor:
            return 0

    base_dir = _storage_root() / (
        _normalize(contractor.contractor_name_normalized or contractor.contractor_name)
    )
    base_dir.mkdir(parents=True, exist_ok=True)

    state = _load_state(batch)
    created = 0
    groups = _build_page_groups(rows)
    for group in groups:
        master = group[0]
        master_extracted = master.extracted or {}
        document_type_code = normalize_doc_type_code(master_extracted.get("document_type_code"))
        storage_table = resolve_storage_data_table(db, document_type_code)
        if storage_table != "documents":
            _append_stage_event(
                state,
                contractor_name=contractor_name,
                stage="unsupported_storage_table",
                message=(
                    f"SharePoint commit skipped: storage_data_table={storage_table!r} "
                    f"for code {document_type_code!r}"
                ),
                file_name=(master.raw_payload or {}).get("original_filename"),
                is_error=True,
            )
            continue
        document_type = _resolve_document_type(db, document_type_code)
        if not document_type:
            _append_stage_event(
                state,
                contractor_name=contractor_name,
                stage="missing_document_type",
                message=f"Skipping group (no document_type for code {master_extracted.get('document_type_code')!r})",
                file_name=(master.raw_payload or {}).get("original_filename"),
                is_error=True,
            )
            continue

        master_issue = (
            date.fromisoformat(master_extracted["issue_date"])
            if master_extracted.get("issue_date")
            else None
        )
        master_expiry = (
            date.fromisoformat(master_extracted["expiry_date"])
            if master_extracted.get("expiry_date")
            else None
        )
        group_uuid = uuid.uuid4()
        page_count = len(group)

        any_created_in_group = False
        for page_index, item in enumerate(group):
            raw = item.raw_payload or {}
            extracted = item.extracted or {}

            temp_file_path = raw.get("temp_file_path")
            if temp_file_path and Path(temp_file_path).exists():
                file_bytes = Path(temp_file_path).read_bytes()
            else:
                try:
                    file_bytes = source.download_file(raw["drive_id"], raw["sharepoint_item_id"])
                except Exception as exc:
                    _append_stage_event(
                        state,
                        contractor_name=contractor_name,
                        stage="download_failed",
                        message=f"Failed to fetch file for commit: {exc}",
                        file_name=raw.get("original_filename"),
                        is_error=True,
                    )
                    continue

            file_hash = sha256(file_bytes).hexdigest()
            existing_doc = db.execute(
                select(Document)
                .where(Document.deleted_at.is_(None))
                .where(Document.content_hash == file_hash)
                .where(Document.owner_kind == OwnerKind.contractor.value)
                .where(Document.owner_id == contractor.id)
                .where(Document.document_type_id == document_type.id)
            ).scalar_one_or_none()
            if existing_doc:
                _append_stage_event(
                    state,
                    contractor_name=contractor_name,
                    stage="duplicate_skipped",
                    message=f"Duplicate (hash) for {raw.get('original_filename')}: skipped",
                    file_name=raw.get("original_filename"),
                )
                continue

            normalized_filename = _build_target_filename(
                master_issue,
                document_type.label_de or "schein",
                contractor.contractor_name,
                page_index=page_index,
                page_count=page_count,
            )
            target = base_dir / normalized_filename
            try:
                target.write_bytes(file_bytes)
            except Exception as exc:
                _append_stage_event(
                    state,
                    contractor_name=contractor_name,
                    stage="storage_write_failed",
                    message=f"Could not persist final file: {exc}",
                    file_name=raw.get("original_filename"),
                    is_error=True,
                )
                continue

            doc_status = DocumentStatus.assigned.value
            if master_expiry and master_expiry < date.today():
                doc_status = DocumentStatus.expired.value

            doc_notes = json.dumps(
                {
                    "import_batch_id": str(batch.id),
                    "sharepoint_drive_id": raw.get("drive_id"),
                    "sharepoint_item_id": raw.get("sharepoint_item_id"),
                    "sharepoint_web_url": raw.get("web_url"),
                    "source_filename": raw.get("original_filename"),
                    "canonical_filename": normalized_filename,
                },
                ensure_ascii=True,
            )

            doc = Document(
                document_type_id=document_type.id,
                file_path=str(target),
                original_filename=normalized_filename,
                mime_type="application/pdf",
                size_bytes=len(file_bytes),
                source=DocumentSource.sharepoint.value,
                owner_kind=OwnerKind.contractor.value,
                owner_id=contractor.id,
                valid_from=master_issue,
                valid_until=master_expiry,
                reference_no=master_extracted.get("schein_number"),
                content_hash=file_hash,
                sharepoint_item_id=(str(raw["sharepoint_item_id"])[:128] if raw.get("sharepoint_item_id") else None),
                document_group_id=group_uuid,
                page_index=page_index,
                page_count=page_count,
                import_item_id=item.id,
                ocr_text=(raw.get("ocr_text") or None),
                translation_text_de=raw.get("translation_text_de"),
                status=doc_status,
                review_status=ReviewStatus.validated.value,
                notes=doc_notes,
            )
            db.add(doc)
            created += 1
            any_created_in_group = True

            try:
                source.rename_file(raw["drive_id"], raw["sharepoint_item_id"], target.name)
                _append_stage_event(
                    state,
                    contractor_name=contractor_name,
                    stage="sharepoint_rename_ok",
                    message=f"SharePoint renamed to {target.name}",
                    file_name=raw.get("original_filename"),
                )
            except Exception as exc:
                from app.services.contractor_sharepoint_folders import upload_scheine_document_to_sharepoint

                try:
                    if upload_scheine_document_to_sharepoint(
                        db,
                        document=doc,
                        contractor=contractor,
                        document_type=document_type,
                    ):
                        _append_stage_event(
                            state,
                            contractor_name=contractor_name,
                            stage="sharepoint_upload_ok",
                            message=f"SharePoint rename failed; uploaded to contractor folder as {target.name}",
                            file_name=raw.get("original_filename"),
                        )
                    else:
                        raise RuntimeError("upload returned false")
                except Exception as upload_exc:
                    _append_stage_event(
                        state,
                        contractor_name=contractor_name,
                        stage="sharepoint_rename_failed",
                        message=f"SharePoint rename failed: {exc}; upload fallback failed: {upload_exc}",
                        file_name=raw.get("original_filename"),
                        is_error=True,
                    )

        if any_created_in_group:
            _upsert_requirement(
                db,
                contractor.id,
                document_type.id,
                master_expiry,
                bool(document_type.is_mandatory_default),
            )

    _save_state(batch, state)
    return created


def _commit_step(db: Session, batch: ImportBatch, state: dict[str, Any]) -> dict[str, Any]:
    contractor = _current_contractor(state)
    if not contractor:
        state["current_step"] = "done"
        return state
    contractor_name = contractor["name"]
    auto_rejected = _auto_reject_unresolved_candidates(db, batch.id, contractor_name)
    if auto_rejected:
        _append_stage_event(
            state,
            contractor_name=contractor_name,
            stage="auto_reject_unresolved",
            message=f"Auto-rejected {auto_rejected} unresolved candidate(s) before commit",
        )
    created = commit_candidates_for_contractor(db, batch, contractor_name)
    rejected_total = db.execute(
        select(func.count(ImportItem.id))
        .where(ImportItem.batch_id == batch.id)
        .where(ImportItem.raw_payload["contractor_name"].astext == contractor_name)
        .where(ImportItem.review_status == ReviewStatus.rejected.value)
    ).scalar_one()

    state = _load_state(batch)
    queue_idx = int(state.get("current_contractor_index") or 0)
    _set_queue_contractor_status(state, queue_idx, "done")
    state["review_unresolved_count"] = 0
    state["last_commit_stats"] = {
        "contractor_name": contractor_name,
        "auto_rejected_count": int(auto_rejected or 0),
        "validated_committed_count": int(created or 0),
        "rejected_total_count": int(rejected_total or 0),
    }

    idx = queue_idx + 1
    total = len(state.get("queue") or [])
    state["completed_contractors"] = idx
    state["current_contractor_index"] = idx
    state.pop("current_files", None)
    state["current_file_index"] = 0
    state["current_file_name"] = None
    state["current_file_stage"] = None
    state["current_file_message"] = None
    state["current_file_temp_path"] = None
    state["current_file_extracted_preview"] = None
    state["processed_files"] = 0
    state["failed_files"] = 0
    state["remaining_files"] = 0

    if idx >= total:
        state["current_step"] = "done"
        batch.status = ImportBatchStatus.confirmed.value
        batch.finished_at = _now()
        state["message"] = (
            "Import finished. "
            f"Created {created} documents in last commit, "
            f"auto-rejected {auto_rejected} unresolved candidate(s)."
        )
    else:
        state["current_step"] = "scan"
        state["message"] = (
            f"Committed {created} documents for {contractor_name}; "
            f"auto-rejected {auto_rejected} unresolved candidate(s). "
            "Moving to next contractor."
        )
    return state


def advance_job(db: Session, batch_id: UUID) -> tuple[ImportBatch, dict[str, Any]]:
    batch, state = get_job_state(db, batch_id)
    if batch.status == ImportBatchStatus.rejected.value:
        raise ValueError("Job is paused")
    step = state.get("current_step") or "scan"
    if step == "done":
        return batch, state

    if step == "scan":
        state = _scan_step(db, state)
    elif step == "extract":
        state = _extract_step(db, batch, state)
    elif step == "review":
        state = _review_step(db, batch, state)
        # One-click commit: if review step already prepared commit, execute it now.
        if state.get("current_step") == "commit":
            state = _commit_step(db, batch, state)
    elif step == "commit":
        state = _commit_step(db, batch, state)
    else:
        state["current_step"] = "scan"

    _save_state(batch, state)
    db.commit()
    db.refresh(batch)
    return batch, state


def run_contractor(
    db: Session,
    batch_id: UUID,
    queue_index: int,
    *,
    skip_committed_sharepoint_files: bool = False,
) -> tuple[ImportBatch, dict[str, Any]]:
    """Run scan + batch-extract for a single queue entry, stopping at review.

    Uses a row-level status lock to reject concurrent extraction for the same
    queue slot. Optionally skips PDFs already committed (SharePoint item id match).
    """
    batch_locked = db.execute(
        select(ImportBatch).where(ImportBatch.id == batch_id).with_for_update()
    ).scalar_one_or_none()
    if not batch_locked:
        raise ValueError("Import job not found")
    if batch_locked.status == ImportBatchStatus.rejected.value:
        db.commit()
        raise ValueError("Job is paused")

    state = _load_state(batch_locked)
    queue = list(state.get("queue") or [])
    if queue_index < 0 or queue_index >= len(queue):
        db.commit()
        raise ValueError(f"Queue index {queue_index} out of range")

    row = dict(queue[queue_index])
    if row.get("status") == "extracting":
        db.commit()
        raise ValueError(
            "CONTRACTOR_EXTRACT_IN_PROGRESS: dieser Contractor wird bereits extrahiert — bitte warten",
        )

    queue[queue_index] = {**row, "status": "extracting"}
    state["queue"] = queue
    state["current_contractor_index"] = queue_index
    state["current_step"] = "scan"
    state["current_file_index"] = 0
    state["processed_files"] = 0
    state["failed_files"] = 0
    state["remaining_files"] = 0
    state["_skip_committed_this_run"] = bool(skip_committed_sharepoint_files)
    _save_state(batch_locked, state)
    db.commit()

    try:
        state = _scan_step(db, state)
        _save_state(batch_locked, state)
        db.commit()

        if state.get("current_step") == "extract":
            state = _extract_step(db, batch_locked, state)
            _save_state(batch_locked, state)
            db.commit()

        if state.get("current_step") == "review":
            state = _review_step(db, batch_locked, state)
            _save_state(batch_locked, state)
            db.commit()
    except Exception:
        batch_e = db.get(ImportBatch, batch_id)
        if batch_e:
            err_state = _load_state(batch_e)
            _set_queue_contractor_status(err_state, queue_index, "idle")
            err_state.pop("_skip_committed_this_run", None)
            _save_state(batch_e, err_state)
            db.commit()
        raise
    finally:
        batch_f = db.get(ImportBatch, batch_id)
        if batch_f:
            fin_state = _load_state(batch_f)
            if "_skip_committed_this_run" in fin_state:
                fin_state.pop("_skip_committed_this_run", None)
                _save_state(batch_f, fin_state)
                db.commit()

    batch_out = db.get(ImportBatch, batch_id)
    if not batch_out:
        raise ValueError("Import job not found")
    db.refresh(batch_out)
    _, final_state = get_job_state(db, batch_id)
    return batch_out, final_state


def delete_import_candidate(db: Session, batch_id: UUID, candidate_id: UUID) -> None:
    """Remove a staged import candidate (e.g. duplicate)."""
    item = db.get(ImportItem, candidate_id)
    if not item:
        raise ValueError("Candidate not found")
    if item.batch_id != batch_id:
        raise ValueError("Candidate does not belong to this import batch")
    raw = dict(item.raw_payload or {})
    contractor_name = str(raw.get("contractor_name") or "")
    file_name = str(raw.get("original_filename") or "")
    db.delete(item)
    batch = db.get(ImportBatch, batch_id)
    if batch:
        state = _load_state(batch)
        _append_stage_event(
            state,
            contractor_name=contractor_name or state.get("current_contractor_name"),
            stage="candidate_deleted",
            message=(
                f"Candidate deleted from staging: {file_name}"
                if file_name
                else "Candidate deleted from staging"
            ),
        )
        current = _current_contractor(state)
        current_name = str((current or {}).get("name") or "")
        if contractor_name and contractor_name == current_name:
            unresolved = db.execute(
                select(func.count(ImportItem.id))
                .where(ImportItem.batch_id == batch.id)
                .where(ImportItem.raw_payload["contractor_name"].astext == contractor_name)
                .where(
                    ImportItem.review_status.notin_(
                        [ReviewStatus.validated.value, ReviewStatus.rejected.value]
                    )
                )
            ).scalar_one()
            state["review_unresolved_count"] = int(unresolved or 0)
            state["current_step"] = "commit"
            if unresolved > 0:
                state["message"] = (
                    f"{unresolved} candidates still open for {contractor_name}. "
                    "Commit is allowed; open candidates will be auto-rejected."
                )
            else:
                state["message"] = (
                    f"All candidates reviewed for {contractor_name}, ready to commit"
                )
            queue_idx = int(state.get("current_contractor_index") or 0)
            _set_queue_contractor_status(state, queue_idx, "committing")
        _save_state(batch, state)
    db.commit()


def manual_match_folder(
    db: Session,
    batch_id: UUID,
    folder_name: str,
    contractor_id: UUID,
) -> tuple[ImportBatch, dict[str, Any]]:
    """Manually assign an unmatched SharePoint folder to a contractor.

    Moves the folder from `excluded_unmatched` into the active queue if it
    contains PDFs. The mapping is persisted in `state.manual_matches` so the
    folder stays mapped across re-scans within this job.
    """
    batch, state = get_job_state(db, batch_id)
    contractor = db.get(Contractor, contractor_id)
    if not contractor or contractor.deleted_at is not None:
        raise ValueError("Contractor not found or inactive")

    manual_matches = dict(state.get("manual_matches") or {})
    manual_matches[folder_name] = str(contractor.id)
    state["manual_matches"] = manual_matches

    excluded_unmatched = list(state.get("excluded_unmatched") or [])
    queue = list(state.get("queue") or [])
    moved = False
    remaining_unmatched: list[dict[str, Any]] = []
    for row in excluded_unmatched:
        if row.get("name") == folder_name and not moved:
            pdf_count = int(row.get("pdf_count") or 0)
            if pdf_count <= 0:
                remaining_unmatched.append(row)
                continue
            base_items = list(row.get("pdf_inventory") or [])
            if not any((x.get("id") or "").strip() for x in base_items):
                base_items = [
                    {"id": "", "name": fname} for fname in (row.get("pdf_files") or [])
                ]
            inventory = _enrich_pdf_inventory(
                db,
                contractor.id,
                [{"id": str(x.get("id") or ""), "name": str(x.get("name") or "")} for x in base_items],
            )
            queue.append(
                {
                    "name": row["name"],
                    "item_id": row.get("item_id"),
                    "drive_id": row.get("drive_id"),
                    "pdf_count": pdf_count,
                    "pdf_files": list(row.get("pdf_files") or []),
                    "pdf_inventory": inventory,
                    "matched_contractor_id": str(contractor.id),
                    "matched_contractor_name": contractor.contractor_name,
                    "match_source": "manual",
                    "match_score": 1.0,
                    "status": "idle",
                }
            )
            moved = True
            continue
        remaining_unmatched.append(row)

    state["excluded_unmatched"] = remaining_unmatched
    state["queue"] = queue
    state["excluded_unmatched_count"] = len(remaining_unmatched)
    state["queue_count"] = len(queue)
    if state.get("current_step") == "done" and queue:
        state["current_step"] = "scan"
        state["current_contractor_index"] = max(
            0, int(state.get("current_contractor_index") or 0)
        )
        if batch.status == ImportBatchStatus.confirmed.value:
            batch.status = ImportBatchStatus.previewing.value
            batch.finished_at = None
    state["message"] = (
        f"Manual match: '{folder_name}' -> {contractor.contractor_name}"
        if moved
        else f"Manual mapping stored for '{folder_name}' (no PDFs to enqueue)"
    )
    _append_stage_event(
        state,
        contractor_name=folder_name,
        stage="manual_match",
        message=state["message"],
    )
    _save_state(batch, state)
    db.commit()
    db.refresh(batch)
    return batch, state


def pause_job(db: Session, batch_id: UUID) -> ImportBatch:
    batch = db.get(ImportBatch, batch_id)
    if not batch:
        raise ValueError("Import job not found")
    batch.status = ImportBatchStatus.rejected.value
    db.commit()
    db.refresh(batch)
    return batch


def resume_job(db: Session, batch_id: UUID) -> ImportBatch:
    batch = db.get(ImportBatch, batch_id)
    if not batch:
        raise ValueError("Import job not found")
    batch.status = ImportBatchStatus.previewing.value
    db.commit()
    db.refresh(batch)
    return batch


def list_candidates(
    db: Session,
    batch_id: UUID | None = None,
    contractor_name: str | None = None,
) -> list[ImportItem]:
    stmt = select(ImportItem).order_by(ImportItem.created_at.desc())
    if batch_id:
        stmt = stmt.where(ImportItem.batch_id == batch_id)
    if contractor_name:
        stmt = stmt.where(ImportItem.raw_payload["contractor_name"].astext == contractor_name)
    return db.execute(stmt).scalars().all()


def patch_candidate(
    db: Session,
    candidate_id: UUID,
    patch: dict[str, Any],
) -> ImportItem:
    item = db.get(ImportItem, candidate_id)
    if not item:
        raise ValueError("Candidate not found")

    extracted = dict(item.extracted or {})
    raw = dict(item.raw_payload or {})

    if patch.get("contractor_id") is not None:
        raw["contractor_id"] = str(patch["contractor_id"])
    if patch.get("document_type_code") is not None:
        extracted["document_type_code"] = patch["document_type_code"]
    if patch.get("issue_date") is not None:
        extracted["issue_date"] = patch["issue_date"].isoformat()
    if patch.get("expiry_date") is not None:
        extracted["expiry_date"] = patch["expiry_date"].isoformat()
    if patch.get("schein_number") is not None:
        extracted["schein_number"] = patch["schein_number"]
    if patch.get("review_status") is not None:
        item.review_status = patch["review_status"]

    item.raw_payload = raw
    item.extracted = extracted
    item.conflict_reason = None
    db.commit()
    db.refresh(item)
    return item


def merge_candidates_into_group(
    db: Session,
    batch_id: UUID,
    candidate_ids: list[UUID],
) -> str:
    """Assign a shared page_group_id and page_index 0..n-1 to candidates.

    Validates all candidates belong to the same batch and contractor.
    """
    if len(candidate_ids) < 2:
        raise ValueError("Need at least 2 candidates to merge")
    items = db.execute(
        select(ImportItem)
        .where(ImportItem.batch_id == batch_id)
        .where(ImportItem.id.in_(candidate_ids))
    ).scalars().all()
    if len(items) != len(candidate_ids):
        raise ValueError("Not all candidate ids found in this batch")

    contractors = {(i.raw_payload or {}).get("contractor_name") for i in items}
    if len(contractors) != 1:
        raise ValueError("All candidates must belong to the same contractor")

    by_id = {i.id: i for i in items}
    ordered: list[ImportItem] = [by_id[cid] for cid in candidate_ids if cid in by_id]
    group_id = str(uuid.uuid4())
    for idx, item in enumerate(ordered):
        raw = dict(item.raw_payload or {})
        raw["page_group_id"] = group_id
        raw["page_index"] = idx
        item.raw_payload = raw
    db.commit()
    return group_id


def unmerge_group(
    db: Session,
    batch_id: UUID,
    page_group_id: str,
) -> int:
    """Clear page_group_id and page_index for all candidates of the group."""
    items = db.execute(
        select(ImportItem).where(ImportItem.batch_id == batch_id)
    ).scalars().all()
    count = 0
    for item in items:
        raw = item.raw_payload or {}
        if str(raw.get("page_group_id") or "") == str(page_group_id):
            new_raw = dict(raw)
            new_raw.pop("page_group_id", None)
            new_raw.pop("page_index", None)
            item.raw_payload = new_raw
            count += 1
    db.commit()
    return count


def commit_candidates(
    db: Session,
    batch_id: UUID,
    contractor_name: str | None = None,
) -> int:
    batch = db.get(ImportBatch, batch_id)
    if not batch:
        raise ValueError("Import batch not found")
    if contractor_name:
        created = commit_candidates_for_contractor(db, batch, contractor_name)
        db.commit()
        return created

    state = _load_state(batch)
    contractors = [x.get("name") for x in (state.get("queue") or []) if x.get("name")]
    created = 0
    for name in contractors:
        created += commit_candidates_for_contractor(db, batch, name)
    db.commit()
    return created


def certificate_status_for_contractors(db: Session) -> list[dict[str, Any]]:
    """Return the required-codes-only matrix (legacy compat)."""
    contractors = db.execute(
        select(Contractor)
        .where(Contractor.deleted_at.is_(None))
        .order_by(Contractor.contractor_name_normalized.asc())
    ).scalars().all()
    types = db.execute(
        select(DocumentType).where(DocumentType.code.in_(REQUIRED_CODES))
    ).scalars().all()
    type_map = {t.code: t for t in types}

    out: list[dict[str, Any]] = []
    for contractor in contractors:
        latest_docs = {}
        docs = db.execute(
            select(Document)
            .where(Document.owner_kind == OwnerKind.contractor.value)
            .where(Document.owner_id == contractor.id)
            .where(Document.deleted_at.is_(None))
            .order_by(Document.created_at.desc())
        ).scalars().all()
        for doc in docs:
            if doc.document_type_id not in latest_docs:
                latest_docs[doc.document_type_id] = doc

        reqs = db.execute(
            select(ContractorDocumentRequirement).where(
                ContractorDocumentRequirement.contractor_id == contractor.id
            )
        ).scalars().all()
        req_by_type = {r.document_type_id: r for r in reqs}

        certs = []
        for code in REQUIRED_CODES:
            t = type_map.get(code)
            if not t:
                continue
            doc = next((d for d in latest_docs.values() if d.document_type_id == t.id), None)
            req = req_by_type.get(t.id)
            certs.append(
                {
                    "document_type_code": t.code,
                    "document_type_label": t.label_de,
                    "is_required": bool(req.is_mandatory) if req else code in {"a1", "insurance"},
                    "present": doc is not None,
                    "expiry_date": doc.valid_until if doc else (req.expiry_date if req else None),
                    "document_id": doc.id if doc else None,
                }
            )
        out.append(
            {
                "contractor_id": contractor.id,
                "contractor_name": contractor.contractor_name,
                "contractor_first_name": contractor.contractor_first_name,
                "certificates": certs,
            }
        )
    return out


def full_document_matrix(db: Session) -> dict[str, Any]:
    """Return the full Pflichtmatrix: every DocumentType x every Contractor.

    Output shape:
      {
        "document_types": [ { code, label_de, is_mandatory_default }, ... ],
        "rows": [
          {
            "contractor_id", "contractor_name", "contractor_first_name",
            "cells": {
              "<doc_type_code>": {
                  "present": bool, "expiry_date": date|None,
                  "document_id": uuid|None, "is_required": bool,
                  "status": "ok" | "soon" | "expired" | "missing_required" | "missing_optional"
              }
            }
          }
        ]
      }
    """
    types = db.execute(
        select(DocumentType).order_by(DocumentType.code.asc())
    ).scalars().all()
    contractors = db.execute(
        select(Contractor)
        .where(Contractor.deleted_at.is_(None))
        .order_by(Contractor.contractor_name_normalized.asc())
    ).scalars().all()
    reqs = db.execute(select(ContractorDocumentRequirement)).scalars().all()
    req_map = {(r.contractor_id, r.document_type_id): r for r in reqs}

    docs = db.execute(
        select(Document)
        .where(Document.owner_kind == OwnerKind.contractor.value)
        .where(Document.deleted_at.is_(None))
        .order_by(Document.created_at.desc())
    ).scalars().all()
    latest_by_owner_type: dict[tuple, Document] = {}
    for d in docs:
        key = (d.owner_id, d.document_type_id)
        if key not in latest_by_owner_type:
            latest_by_owner_type[key] = d

    today = date.today()
    rows: list[dict[str, Any]] = []
    for c in contractors:
        cells: dict[str, dict[str, Any]] = {}
        for t in types:
            doc = latest_by_owner_type.get((c.id, t.id))
            req = req_map.get((c.id, t.id))
            is_required = (
                bool(req.is_mandatory)
                if req
                else bool(t.is_mandatory_default)
            )
            expiry = doc.valid_until if doc else (req.expiry_date if req else None)
            status = "missing_optional"
            if doc:
                if expiry and expiry < today:
                    status = "expired"
                elif expiry and (expiry - today).days <= 30:
                    status = "soon"
                else:
                    status = "ok"
            else:
                status = "missing_required" if is_required else "missing_optional"
            cells[t.code] = {
                "present": doc is not None,
                "expiry_date": expiry.isoformat() if expiry else None,
                "document_id": str(doc.id) if doc else None,
                "is_required": is_required,
                "status": status,
            }
        rows.append(
            {
                "contractor_id": str(c.id),
                "contractor_name": c.contractor_name,
                "contractor_first_name": c.contractor_first_name,
                "cells": cells,
            }
        )
    return {
        "document_types": [
            {
                "code": t.code,
                "label_de": t.label_de,
                "is_mandatory_default": bool(t.is_mandatory_default),
            }
            for t in types
        ],
        "rows": rows,
    }


def expiring_certificates_dashboard(
    db: Session,
    *,
    within_days: int = 30,
    limit: int = 200,
) -> dict[str, Any]:
    """Return expiring/expired contractor certificates for dashboard usage.

    Rule:
      - only document types with `has_expiry = true`
      - latest document per (contractor, document_type)
      - include rows where valid_until < today (expired) OR
        valid_until <= today + within_days (expiring soon)
    """
    window_days = max(1, min(int(within_days or 30), 365))
    row_limit = max(1, min(int(limit or 200), 1000))
    today = date.today()
    soon_boundary = today.fromordinal(today.toordinal() + window_days)

    contractors = db.execute(
        select(Contractor).where(Contractor.deleted_at.is_(None))
    ).scalars().all()
    contractor_by_id = {str(c.id): c for c in contractors}

    expiry_types = db.execute(
        select(DocumentType).where(
            DocumentType.deleted_at.is_(None),
            DocumentType.has_expiry.is_(True),
        )
    ).scalars().all()
    type_by_id = {str(t.id): t for t in expiry_types}
    if not type_by_id:
        return {
            "today": today.isoformat(),
            "within_days": window_days,
            "items": [],
            "counts": {"expired": 0, "soon": 0},
        }

    docs = db.execute(
        select(Document)
        .where(
            Document.deleted_at.is_(None),
            Document.owner_kind == OwnerKind.contractor.value,
            Document.document_type_id.in_([UUID(k) for k in type_by_id.keys()]),
            Document.valid_until.is_not(None),
        )
        .order_by(Document.created_at.desc())
    ).scalars().all()

    latest_by_owner_type: dict[tuple[str, str], Document] = {}
    for d in docs:
        owner_key = str(d.owner_id) if d.owner_id else ""
        type_key = str(d.document_type_id)
        key = (owner_key, type_key)
        if key not in latest_by_owner_type:
            latest_by_owner_type[key] = d

    items: list[dict[str, Any]] = []
    for (_owner_key, _type_key), doc in latest_by_owner_type.items():
        if not doc.owner_id or not doc.valid_until:
            continue
        contractor = contractor_by_id.get(str(doc.owner_id))
        dtype = type_by_id.get(str(doc.document_type_id))
        if not contractor or not dtype:
            continue

        expiry = doc.valid_until
        if expiry < today:
            status = "expired"
            days_until = -int((today - expiry).days)
        elif expiry <= soon_boundary:
            status = "soon"
            days_until = int((expiry - today).days)
        else:
            continue

        items.append(
            {
                "contractor_id": str(contractor.id),
                "contractor_name": contractor.contractor_name,
                "contractor_first_name": contractor.contractor_first_name,
                "contractor_email": contractor.contractor_email,
                "document_type_code": dtype.code,
                "document_type_label": dtype.label_de or dtype.code,
                "valid_until": expiry.isoformat(),
                "status": status,
                "days_until": days_until,
                "document_id": str(doc.id),
            }
        )

    items.sort(key=lambda x: (0 if x["status"] == "expired" else 1, str(x["valid_until"])))
    items = items[:row_limit]
    expired_count = sum(1 for i in items if i.get("status") == "expired")
    soon_count = sum(1 for i in items if i.get("status") == "soon")
    return {
        "today": today.isoformat(),
        "within_days": window_days,
        "items": items,
        "counts": {"expired": int(expired_count), "soon": int(soon_count)},
    }
