"""Repair inconsistent Mail-Stage attachment states.

Fixes historical rows like:
- ocr_status queued/processing/failed although text already exists
- text_is_empty mismatches
- missing pipeline_state.contract snapshot
"""
from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.mail_stage import MailStageAttachment


def _contract(row: MailStageAttachment, features: dict) -> dict:
    text_original = str(features.get("invoices_text_original") or row.ocr_text or "").strip()
    text_german = str(features.get("invoice_text_german") or features.get("translation_text_de") or "").strip()
    has_text = bool(text_original or text_german)
    classification_hint = str(features.get("classification_hint") or row.extracted_classification or "").strip()
    classification_ready = bool(classification_hint)
    has_error = any(str(flag or "").startswith("analyze_failed:") for flag in list(features.get("analysis_flags") or []))
    analysis_status = "ready"
    if has_error:
        analysis_status = "error"
    elif str(row.ocr_status or "") == "processing":
        analysis_status = "processing"
    elif not has_text or (has_text and not classification_ready):
        analysis_status = "pending"
    return {
        "text_ready": has_text,
        "classification_ready": classification_ready,
        "needs_text_extraction": not has_text,
        "needs_classification": has_text and not classification_ready,
        "vision_needed": False if has_text else True,
        "analysis_status": analysis_status,
    }


def _merge_pipeline(features: dict, contract: dict) -> dict:
    pipeline = dict(features.get("pipeline_state") or {})
    stages = dict(pipeline.get("stages") or {})
    stages["text_extraction"] = {"status": "done" if contract["text_ready"] else "pending", "percent": 100 if contract["text_ready"] else 0}
    stages["classification"] = {"status": "done" if contract["classification_ready"] else "pending", "percent": 100 if contract["classification_ready"] else 0}
    stages["vision"] = {"status": "pending" if contract["vision_needed"] else "skipped", "percent": 0 if contract["vision_needed"] else 100}
    pipeline["stages"] = stages
    pipeline["contract"] = contract
    if contract["analysis_status"] == "error":
        pipeline["current_step"] = "error"
        pipeline["overall_percent"] = 0
    elif contract["needs_text_extraction"]:
        pipeline["current_step"] = "text_extraction"
        pipeline["overall_percent"] = 25
    elif contract["needs_classification"]:
        pipeline["current_step"] = "classification"
        pipeline["overall_percent"] = 70
    else:
        pipeline["current_step"] = "finalize"
        pipeline["overall_percent"] = 100
    return pipeline


def main() -> None:
    parser = argparse.ArgumentParser(description="Repair inconsistent mail-stage attachment states.")
    parser.add_argument("--apply", action="store_true", help="Persist repairs (default is dry-run).")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        rows = db.execute(
            select(MailStageAttachment).where(MailStageAttachment.deleted_at.is_(None))
        ).scalars().all()
        summary = {
            "scanned": len(rows),
            "repaired_status_to_done": 0,
            "repaired_text_empty_flag": 0,
            "repaired_pipeline_contract": 0,
            "changed_ids": [],
            "dry_run": not args.apply,
            "generated_at": datetime.now(UTC).isoformat(),
        }
        for row in rows:
            changed = False
            features = dict(row.extracted_features or {})
            text_ready = bool(str(features.get("invoices_text_original") or row.ocr_text or "").strip() or str(features.get("invoice_text_german") or features.get("translation_text_de") or "").strip())
            if text_ready and str(row.ocr_status or "") in {"queued", "processing", "failed"}:
                row.ocr_status = "done"
                summary["repaired_status_to_done"] += 1
                changed = True
            expected_text_empty = not text_ready
            if bool(row.text_is_empty) != expected_text_empty:
                row.text_is_empty = expected_text_empty
                summary["repaired_text_empty_flag"] += 1
                changed = True
            contract = _contract(row, features)
            pipeline = _merge_pipeline(features, contract)
            if features.get("pipeline_state") != pipeline:
                features["pipeline_state"] = pipeline
                summary["repaired_pipeline_contract"] += 1
                changed = True
            if changed:
                features["repair_marker"] = "repair_mailstage_attachment_states"
                row.extracted_features = features
                summary["changed_ids"].append(str(row.id))
        if args.apply:
            db.commit()
        else:
            db.rollback()
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    main()

