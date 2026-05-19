"""One-off Text-First report for a 50-mail stage batch."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document import Document
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services.text_extraction import extract_text_from_pdf_bytes


@dataclass
class AttachmentEval:
    attachment_id: str
    item_id: str
    message_id: str
    name: str
    is_pdf: bool
    storage_exists: bool
    pypdf_text_len: int
    ocr_text_len: int
    translation_len: int
    cache_source: str
    ocr_needed: bool
    vision_candidate: bool


def _bool_percent(part: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round((part / total) * 100.0, 2)


def build_report(*, mailbox: str, top: int, source_folder_id: str | None = None) -> dict:
    db = SessionLocal()
    try:
        item_stmt = (
            select(MailStageItem)
            .where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.mailbox == mailbox,
            )
            .order_by(MailStageItem.created_at.desc())
            .limit(max(1, min(int(top), 200)))
        )
        if source_folder_id:
            item_stmt = item_stmt.where(MailStageItem.source_folder_id == source_folder_id)
        items = db.execute(item_stmt).scalars().all()
        item_ids = [it.id for it in items]
        if not item_ids:
            return {
                "mailbox": mailbox,
                "top": top,
                "source_folder_id": source_folder_id,
                "items": 0,
                "attachments": 0,
                "message": "No stage items found for criteria.",
            }

        att_rows = db.execute(
            select(MailStageAttachment)
            .where(
                MailStageAttachment.deleted_at.is_(None),
                MailStageAttachment.mail_stage_item_id.in_(item_ids),
            )
            .order_by(MailStageAttachment.created_at.desc())
        ).scalars().all()

        message_by_item = {str(it.id): str(it.message_id or "") for it in items}
        item_by_id = {str(it.id): it for it in items}
        attachments_done_by_message_hash: set[tuple[str, str]] = set()
        for att in att_rows:
            if att.ocr_status == "done" and str(att.ocr_text or "").strip():
                msg = message_by_item.get(str(att.mail_stage_item_id), "")
                attachments_done_by_message_hash.add((msg, str(att.file_hash or "").strip()))

        docs_by_hash: dict[str, Document] = {}
        hashes = sorted({str(a.file_hash or "").strip() for a in att_rows if str(a.file_hash or "").strip()})
        if hashes:
            docs = db.execute(
                select(Document)
                .where(
                    Document.deleted_at.is_(None),
                    Document.content_hash.in_(hashes),
                )
                .order_by(Document.created_at.desc())
            ).scalars().all()
            for doc in docs:
                h = str(doc.content_hash or "").strip()
                if h and h not in docs_by_hash:
                    docs_by_hash[h] = doc

        evaluations: list[AttachmentEval] = []
        invoice_finalize_complete_by_item: dict[str, bool] = {}
        text_ready_by_item: dict[str, bool] = {}
        race_incidents = 0
        for att in att_rows:
            att_id = str(att.id)
            item_id = str(att.mail_stage_item_id)
            message_id = message_by_item.get(item_id, "")
            name = str(att.attachment_name or "")
            mime = str(att.mime_type or "").lower()
            is_pdf = name.lower().endswith(".pdf") or ("pdf" in mime)
            storage = Path(str(att.storage_path or ""))
            storage_exists = storage.exists()

            pypdf_len = 0
            if is_pdf and storage_exists:
                try:
                    pypdf_len = len((extract_text_from_pdf_bytes(storage.read_bytes()) or "").strip())
                except Exception:
                    pypdf_len = 0

            features = dict(att.extracted_features or {})
            pipeline_contract = dict(dict(features.get("pipeline_state") or {}).get("contract") or {})
            ocr_text_len = len(str(att.ocr_text or "").strip())
            translation_len = len(str(features.get("invoice_text_german") or features.get("translation_text_de") or "").strip())
            hash_key = str(att.file_hash or "").strip()
            doc = docs_by_hash.get(hash_key)
            cache_source = "none"
            if ocr_text_len > 0:
                cache_source = "attachment_done"
            elif (message_id, hash_key) in attachments_done_by_message_hash:
                cache_source = "message_hash_cache"
            elif doc is not None and str(doc.ocr_text or "").strip():
                cache_source = "document_hash_cache"
            elif is_pdf and pypdf_len > 0:
                cache_source = "pdf_textlayer"

            ocr_needed = cache_source == "none"
            likely_invoice = any(tok in name.lower() for tok in ("rechnung", "invoice", "faktura", "fv"))
            vision_candidate = bool(is_pdf and ocr_needed and likely_invoice)
            invoice_preview = dict(features.get("invoice_preview_cached") or {})
            finalize_contract = dict(invoice_preview.get("finalize_contract") or {})
            if bool(finalize_contract.get("finalize_contract_complete")):
                invoice_finalize_complete_by_item[item_id] = True
            if item_id not in text_ready_by_item:
                text_ready_by_item[item_id] = True
            text_ready_by_item[item_id] = bool(text_ready_by_item[item_id] and (att.ocr_status == "done"))
            if att.ocr_status == "processing" and pipeline_contract.get("analysis_status") == "ready":
                race_incidents += 1

            evaluations.append(
                AttachmentEval(
                    attachment_id=att_id,
                    item_id=item_id,
                    message_id=message_id,
                    name=name,
                    is_pdf=is_pdf,
                    storage_exists=storage_exists,
                    pypdf_text_len=pypdf_len,
                    ocr_text_len=ocr_text_len,
                    translation_len=translation_len,
                    cache_source=cache_source,
                    ocr_needed=ocr_needed,
                    vision_candidate=vision_candidate,
                )
            )

        total = len(evaluations)
        pdf_total = sum(1 for e in evaluations if e.is_pdf)
        textlayer_pdf = sum(1 for e in evaluations if e.is_pdf and e.pypdf_text_len > 0)
        ocr_needed = sum(1 for e in evaluations if e.ocr_needed)
        vision_candidates = sum(1 for e in evaluations if e.vision_candidate)
        hash_cache_hits = sum(1 for e in evaluations if e.cache_source in {"message_hash_cache", "document_hash_cache"})
        cache_counter = Counter(e.cache_source for e in evaluations)
        invoice_item_ids = [
            item_id
            for item_id, item in item_by_id.items()
            if str(item.classification_type or "").strip() in {"subcontractor_invoice", "supplier_invoice"}
        ]
        logical_23_23_count = sum(1 for item_id in invoice_item_ids if invoice_finalize_complete_by_item.get(item_id))
        logical_23_23_rate = _bool_percent(logical_23_23_count, len(invoice_item_ids))
        ready_items = 0
        needs_review_items = 0
        matched_invoice_items = 0
        for item_id, item in item_by_id.items():
            is_invoice = str(item.classification_type or "").strip() in {"subcontractor_invoice", "supplier_invoice"}
            text_ready_item = bool(text_ready_by_item.get(item_id))
            finalize_ready_item = bool(invoice_finalize_complete_by_item.get(item_id))
            matching_status = str(item.matching_status or "")
            if matching_status == "needs_review":
                needs_review_items += 1
            if is_invoice and matching_status == "matched":
                matched_invoice_items += 1
            item_ready = bool(
                text_ready_item
                and matching_status == "matched"
                and ((not is_invoice) or finalize_ready_item)
            )
            if item_ready:
                ready_items += 1
        ready_rate = _bool_percent(ready_items, len(items))
        rework_rate = _bool_percent(needs_review_items, len(items))
        match_precision = _bool_percent(matched_invoice_items, len(invoice_item_ids))

        report = {
            "generated_at": datetime.now(UTC).isoformat(),
            "mailbox": mailbox,
            "top": int(top),
            "source_folder_id": source_folder_id,
            "items": len(items),
            "attachments": total,
            "pdf_attachments": pdf_total,
            "pdf_with_textlayer": textlayer_pdf,
            "pdf_with_textlayer_percent": _bool_percent(textlayer_pdf, pdf_total),
            "ocr_needed_count": ocr_needed,
            "ocr_needed_percent": _bool_percent(ocr_needed, total),
            "vision_candidate_count": vision_candidates,
            "vision_candidate_percent": _bool_percent(vision_candidates, total),
            "hash_cache_hits_count": hash_cache_hits,
            "hash_cache_hits_percent": _bool_percent(hash_cache_hits, total),
            "kpis": {
                "ready_rate_percent": ready_rate,
                "logical_23_23_count": logical_23_23_count,
                "logical_23_23_rate_percent": logical_23_23_rate,
                "match_precision_percent": match_precision,
                "rework_rate_percent": rework_rate,
                "race_incidents": int(race_incidents),
            },
            "cache_source_breakdown": dict(cache_counter),
            "top_blockers": {
                "missing_storage_files": sum(1 for e in evaluations if not e.storage_exists),
                "pdf_without_textlayer": sum(1 for e in evaluations if e.is_pdf and e.pypdf_text_len == 0),
            },
            "sample_rows": [
                {
                    "attachment_id": e.attachment_id,
                    "item_id": e.item_id,
                    "message_id": e.message_id,
                    "name": e.name,
                    "cache_source": e.cache_source,
                    "pypdf_text_len": e.pypdf_text_len,
                    "ocr_needed": e.ocr_needed,
                    "vision_candidate": e.vision_candidate,
                }
                for e in evaluations[:20]
            ],
        }
        return report
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="One-off text-first report for latest stage batch.")
    parser.add_argument("--mailbox", default="kai@askb.eu", help="Mailbox to inspect")
    parser.add_argument("--top", type=int, default=50, help="How many latest stage messages to inspect")
    parser.add_argument("--source-folder-id", default=None, help="Optional folder filter")
    parser.add_argument(
        "--out-json",
        default=None,
        help="Optional output path for JSON report (defaults to backend/scripts/output/...)",
    )
    args = parser.parse_args()

    report = build_report(
        mailbox=str(args.mailbox).strip() or "kai@askb.eu",
        top=max(1, min(int(args.top), 200)),
        source_folder_id=(str(args.source_folder_id).strip() or None) if args.source_folder_id is not None else None,
    )

    output_path = args.out_json
    if not output_path:
        out_dir = Path(__file__).resolve().parent / "output"
        out_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        output_path = str(out_dir / f"mailstage_textfirst_report_{ts}.json")

    Path(output_path).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    text_path = str(Path(output_path).with_suffix(".txt"))
    lines = [
        "Mail-Stage Text-First Report",
        f"generated_at: {report.get('generated_at')}",
        f"mailbox: {report.get('mailbox')} | top: {report.get('top')} | source_folder_id: {report.get('source_folder_id')}",
        f"items: {report.get('items')} | attachments: {report.get('attachments')}",
        (
            f"pdf_with_textlayer: {report.get('pdf_with_textlayer')} / {report.get('pdf_attachments')}"
            f" ({report.get('pdf_with_textlayer_percent')}%)"
        ),
        f"ocr_needed: {report.get('ocr_needed_count')} ({report.get('ocr_needed_percent')}%)",
        f"vision_candidates: {report.get('vision_candidate_count')} ({report.get('vision_candidate_percent')}%)",
        f"hash_cache_hits: {report.get('hash_cache_hits_count')} ({report.get('hash_cache_hits_percent')}%)",
        f"kpis: {json.dumps(report.get('kpis') or {}, ensure_ascii=False)}",
        f"cache_source_breakdown: {json.dumps(report.get('cache_source_breakdown') or {}, ensure_ascii=False)}",
        f"top_blockers: {json.dumps(report.get('top_blockers') or {}, ensure_ascii=False)}",
    ]
    Path(text_path).write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"Report written: {output_path}")
    print(f"Summary written: {text_path}")
    print(
        json.dumps(
            {
                "items": report.get("items"),
                "attachments": report.get("attachments"),
                "pdf_with_textlayer_percent": report.get("pdf_with_textlayer_percent"),
                "ocr_needed_percent": report.get("ocr_needed_percent"),
                "vision_candidate_percent": report.get("vision_candidate_percent"),
                "hash_cache_hits_percent": report.get("hash_cache_hits_percent"),
                "kpis": report.get("kpis") or {},
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()

