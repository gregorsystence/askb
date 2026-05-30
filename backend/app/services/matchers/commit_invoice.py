"""Commit handler for invoice document types (documents_invoices)."""
from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.services.matchers.commit_types import CommitResult, CommitTarget
from app.services.matchers.types import Decision

logger = logging.getLogger(__name__)


def _ensure_committed_file(
    db: Session,
    *,
    row: Any,
    source_path: Path,
    item: Any,
    att: Any,
    suggestion: dict[str, Any],
    extra: dict[str, Any],
) -> None:
    """Guarantee a committed invoice row has a physical file at its ``file_path``.

    Only the brand-new commit branch copies the file; the enrich/duplicate branches
    inherit a ``file_path`` that may reference a file that was moved (supersede) or
    never written. Since ``source_path`` is already verified to exist, repair the
    row from it so the invoice list never shows "Fehlt" for a committed row.
    """
    try:
        current = str(getattr(row, "file_path", "") or "").strip()
        if current and Path(current).exists():
            return
        target = Path(current) if current else None
        if target is None:
            builder = extra.get("incoming_invoice_path_builder")
            if not callable(builder):
                logger.warning(
                    "commit_invoice_file_repair_no_path row_id=%s",
                    getattr(row, "id", None),
                )
                return
            target = Path(builder(item, att, suggestion=suggestion))
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, target)
        row.file_path = str(target)
        row.new_filename = target.name
        db.add(row)
        logger.info(
            "commit_invoice_file_repaired row_id=%s target=%s",
            getattr(row, "id", None),
            target,
        )
    except Exception as exc:
        logger.exception(
            "commit_invoice_file_repair_failed row_id=%s err=%s",
            getattr(row, "id", None),
            exc,
        )


def _has_value(value: Any) -> bool:
    if isinstance(value, bool):
        return True
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return True
    return str(value).strip() != ""


def _commit_gate(preview: dict[str, Any] | None, *, force: bool = False) -> tuple[bool, dict[str, Any]]:
    """Return (eligible, edge_case_report). Commit only when finalize_contract_complete."""
    preview = dict(preview or {})
    finalize = dict(preview.get("finalize_contract") or {})
    complete = bool(finalize.get("finalize_contract_complete"))
    blocking = list(finalize.get("blocking_reasons") or [])
    required_missing = list(preview.get("required_missing") or finalize.get("required_missing") or [])
    validation_flags = list(preview.get("validation_flags") or finalize.get("validation_flags") or [])

    report: dict[str, Any] = {
        "edge_case_code": None,
        "handler_used": None,
        "handler_pending": None,
        "missing_for_100_percent": required_missing,
        "blocking_reasons": blocking,
        "validation_flags": validation_flags,
        "suggested_actions": [],
    }

    if force:
        return True, report

    if complete and not blocking:
        report["edge_case_code"] = "standard_path_complete"
        return True, report

    # Explicit user commit from Stage-1: allow when there are no functional blockers.
    # finalize_contract_complete can stay false when SU master address is incomplete in DB
    # or optional policy-tracked party lines were not extracted — invoice core is still committable.
    prefill = dict(preview.get("prefill") or {})
    has_invoice_core = all(
        _has_value(prefill.get(key)) for key in ("invoice_nr", "invoice_date", "value_gross_euro")
    )
    if not blocking and not required_missing and has_invoice_core:
        report["edge_case_code"] = "user_commit_no_functional_blockers"
        report["missing_for_100_percent"] = [
            field
            for field, status in dict(finalize.get("field_status") or {}).items()
            if str(status or "") == "missing_invalid"
        ]
        return True, report

    if preview.get("invoice_type") == "outgoing":
        report["edge_case_code"] = "outgoing_party_swap"
        report["handler_pending"] = "outgoing_party_swap"
    elif preview.get("batch_invoice_forward"):
        report["edge_case_code"] = "batch_forward_multi_invoice"
        report["handler_pending"] = "batch_forward_multi_invoice"
    elif "mandant_partial" in validation_flags or not preview.get("mandant_match"):
        report["edge_case_code"] = "mandant_partial_match"
        report["handler_pending"] = "mandant_partial_name_fuzzy"
    elif "vat_equals_total_implausible" in validation_flags:
        report["edge_case_code"] = "reverse_charge_13b"
        report["handler_pending"] = "reverse_charge_13b"

    if required_missing:
        report["suggested_actions"].append(f"fill_required:{','.join(required_missing[:8])}")
    if blocking:
        report["suggested_actions"].append(f"resolve_blocking:{','.join(blocking[:8])}")

    return False, report


def commit_invoice_document(
    db: Session,
    *,
    doc_type_code: str,
    decision: Decision | None,
    target: CommitTarget,
    user_fields: dict[str, Any] | None = None,
) -> CommitResult:
    """Persist invoice row to documents_invoices (or wrong table) with 100% gate."""
    from app.services import document_invoices
    from app.services import invoice_commit_resolution

    extra = dict(target.extra or {})
    suggestion = {**dict(extra.get("suggestion") or {}), **dict(user_fields or {})}
    preview = dict(extra.get("preview") or {})
    prepared = dict(extra.get("prepared") or {})
    default_payload = dict(extra.get("default_payload") or {})
    source_email_id = extra.get("source_email_id")
    item = target.stage_item
    att = target.stage_attachment
    force_commit = bool(extra.get("force_commit"))

    eligible, edge_report = _commit_gate(preview, force=force_commit)
    if not eligible:
        return CommitResult(
            status="blocked",
            message="commit_not_eligible",
            skipped=True,
            details={
                "commit_eligible": False,
                "edge_case_report": edge_report,
                "doc_type_code": doc_type_code,
            },
        )

    if decision and decision.blocking_reasons and not force_commit:
        return CommitResult(
            status="blocked",
            message="decision_blocking_reasons",
            skipped=True,
            details={
                "commit_eligible": False,
                "blocking_reasons": list(decision.blocking_reasons),
            },
        )

    source_path = Path(str(prepared.get("primary_path") or target.file_path or ""))
    if prepared.get("convert_error") or not source_path.exists():
        return CommitResult(
            status="missing_file",
            message=str(prepared.get("convert_error") or "file_path_missing"),
            skipped=True,
        )

    sender_type = str(default_payload.get("sender_type") or extra.get("sender_type") or "")
    sender_reference_id = str(default_payload.get("sender_reference_id") or extra.get("sender_reference_id") or "")
    storage_table = str(default_payload.get("storage_data_table") or "documents_invoices")

    user_role = (att.extracted_features or {}).get("invoice_resolution_role_override") if att else None
    resolution = invoice_commit_resolution.evaluate_invoice_commit_resolution(
        db,
        item=item,
        attachment=att,
        suggestion={**suggestion, "sender_type": sender_type, "sender_reference_id": sender_reference_id},
        user_resolution_role=user_role,
    )
    storage_target = resolution.get("storage_table") or storage_table
    default_payload["invoice_correct"] = resolution.get("invoice_correct", True)
    default_payload["invoice_correct_reason"] = resolution.get("invoice_correct_reason")
    default_payload["invoice_correct_source"] = resolution.get("invoice_correct_source")
    default_payload["storage_data_table"] = storage_target
    notes_payload = {
        "duplicate_group_id": resolution.get("duplicate_group_id"),
        "duplicate_resolution_role": resolution.get("resolution_role"),
        "duplicate_resolution_score": resolution.get("resolution_score"),
        "duplicate_resolution_reasons": resolution.get("resolution_reasons") or [],
    }
    if resolution.get("timesheet_evidence"):
        notes_payload["invoice_correct_evidence"] = resolution.get("timesheet_evidence")
    if resolution.get("thread_reply_evidence"):
        notes_payload["thread_reply_evidence"] = resolution.get("thread_reply_evidence")
    default_payload["notes"] = json.dumps(notes_payload, ensure_ascii=False, default=str)

    if _has_value(suggestion.get("tax_id")) and not _has_value(default_payload.get("tax_id")):
        default_payload["tax_id"] = suggestion.get("tax_id")
    prefill = dict(preview.get("prefill") or {})
    if _has_value(prefill.get("tax_id")) and not _has_value(default_payload.get("tax_id")):
        default_payload["tax_id"] = prefill.get("tax_id")

    from app.services import document_invoices_wrong as diw

    from app.services.document_integrity.orchestrator import classify_commit_integrity
    from app.services.document_integrity.types import IntegrityClass
    from app.services.document_integrity.lineage_store import link_version_pair
    from app.services.document_integrity.content_matcher import invoice_row_business_key

    integrity_class = classify_commit_integrity(
        db,
        content_hash=str(default_payload.get("content_hash") or ""),
        sender_type=sender_type,
        sender_reference_id=sender_reference_id,
        invoice_nr=default_payload.get("invoice_nr"),
        invoice_date=default_payload.get("invoice_date"),
        subject=item.subject if item else None,
        filename=att.attachment_name if att else None,
        text=(att.extracted_features or {}).get("invoice_text_german") if att else None,
        is_correction_flag=resolution.get("is_correction"),
    )
    notes_payload["integrity_class"] = integrity_class.value

    existing_duplicate = document_invoices.find_invoice_duplicate_by_business_key(
        db,
        sender_type=sender_type,
        sender_reference_id=sender_reference_id,
        invoice_nr=default_payload.get("invoice_nr"),
        invoice_date=default_payload.get("invoice_date"),
        content_hash=default_payload.get("content_hash"),
    )
    prior_for_version = existing_duplicate
    if existing_duplicate is not None and storage_target == "documents_invoices":
        if integrity_class != IntegrityClass.version_lineage:
            if resolution.get("resolution_role") == "final_candidate":
                invoice_commit_resolution.apply_supersede_moves(
                    db,
                    sender_type=sender_type,
                    sender_reference_id=sender_reference_id,
                    invoice_nr=default_payload.get("invoice_nr"),
                    new_final_id=existing_duplicate.id,
                )
            document_invoices.enrich_invoice_from_commit_payload(
                db,
                row=existing_duplicate,
                payload=default_payload,
                source_stage_item_id=item.id if item else None,
                source_email_id=source_email_id,
            )
            diw.set_invoice_correctness(
                db,
                row=existing_duplicate,
                invoice_correct=bool(default_payload.get("invoice_correct", True)),
                reason=default_payload.get("invoice_correct_reason"),
                source=default_payload.get("invoice_correct_source"),
            )
            _ensure_committed_file(
                db,
                row=existing_duplicate,
                source_path=source_path,
                item=item,
                att=att,
                suggestion=suggestion,
                extra=extra,
            )
            mark_pending = extra.get("mark_sharepoint_pending")
            if callable(mark_pending):
                mark_pending(existing_duplicate)
            return CommitResult(
                status="committed",
                document_id=existing_duplicate.id,
                details={
                    "duplicate_enriched": True,
                    "commit_eligible": True,
                    "integrity_class": integrity_class.value,
                },
            )

    if storage_target == "documents_invoices_wrong":
        wrong_path_builder = extra.get("wrong_invoice_path_builder")
        if not callable(wrong_path_builder):
            return CommitResult(status="error", message="wrong_path_builder_missing", skipped=True)
        target_path = wrong_path_builder(att, suggestion=suggestion, item=item)
        shutil.copy2(source_path, target_path)
        default_payload["file_path"] = str(target_path)
        default_payload["new_filename"] = target_path.name
        default_payload["invoice_correct"] = False
        wrong_row = diw.upsert_wrong_by_storage_payload(
            db,
            payload=default_payload,
            source_stage_item_id=item.id if item else None,
            source_email_id=source_email_id,
        )
        mark_wrong = extra.get("mark_wrong_sharepoint_pending")
        if callable(mark_wrong):
            mark_wrong(wrong_row)
        return CommitResult(status="committed", document_id=wrong_row.id, details={"storage": "wrong"})

    if resolution.get("resolution_role") == "final_candidate" and integrity_class != IntegrityClass.version_lineage:
        invoice_commit_resolution.apply_supersede_moves(
            db,
            sender_type=sender_type,
            sender_reference_id=sender_reference_id,
            invoice_nr=default_payload.get("invoice_nr"),
            new_final_id=None,
        )

    same_hash = document_invoices.get_invoice_by_content_hash(
        db, content_hash=default_payload.get("content_hash") or ""
    )
    if same_hash is not None:
        document_invoices.enrich_invoice_from_commit_payload(
            db,
            row=same_hash,
            payload=default_payload,
            source_stage_item_id=item.id if item else None,
            source_email_id=source_email_id,
        )
        diw.set_invoice_correctness(
            db,
            row=same_hash,
            invoice_correct=bool(default_payload.get("invoice_correct", True)),
            reason=default_payload.get("invoice_correct_reason"),
            source=default_payload.get("invoice_correct_source"),
        )
        _ensure_committed_file(
            db,
            row=same_hash,
            source_path=source_path,
            item=item,
            att=att,
            suggestion=suggestion,
            extra=extra,
        )
        mark_pending = extra.get("mark_sharepoint_pending")
        if callable(mark_pending):
            mark_pending(same_hash)
        return CommitResult(status="committed", document_id=same_hash.id, details={"content_hash_match": True})

    incoming_path_builder = extra.get("incoming_invoice_path_builder")
    if not callable(incoming_path_builder):
        return CommitResult(status="error", message="incoming_path_builder_missing", skipped=True)
    target_path = incoming_path_builder(item, att, suggestion=suggestion)
    shutil.copy2(source_path, target_path)
    default_payload["file_path"] = str(target_path)
    default_payload["new_filename"] = target_path.name
    invoice_row = document_invoices.upsert_invoice_by_storage_payload(
        db,
        payload=default_payload,
        source_stage_item_id=item.id if item else None,
        source_email_id=source_email_id,
    )
    if integrity_class == IntegrityClass.version_lineage and prior_for_version is not None:
        link_version_pair(
            db,
            new_row=invoice_row,
            prior_row=prior_for_version,
            business_key=invoice_row_business_key(prior_for_version),
        )
    diw.set_invoice_correctness(
        db,
        row=invoice_row,
        invoice_correct=bool(default_payload.get("invoice_correct", True)),
        reason=default_payload.get("invoice_correct_reason"),
        source=default_payload.get("invoice_correct_source"),
    )
    mark_pending = extra.get("mark_sharepoint_pending")
    if callable(mark_pending):
        mark_pending(invoice_row)
    return CommitResult(
        status="committed",
        document_id=invoice_row.id,
        details={"commit_eligible": True, "edge_case_report": edge_report},
    )


__all__ = ["commit_invoice_document", "_commit_gate"]
