"""Audit IASP detection rate across current mail_stage_items.

Scans all non-deleted stage items and their attachments, runs the IASP detection
logic, and reports:
  - Total items scanned
  - Items flagged as IASP-related
  - Items flagged as IASP-Mandant-Invoice (whitelisted)
  - Detection breakdown by signal source (subject, body, filename, ocr_text, extracted_features)
  - Items with IASP tokens in document text that were NOT detected (missed)

Usage:
    cd backend
    .venv/bin/python scripts/iasp_detection_audit.py [--verbose]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select
from app.core.db import SessionLocal
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services.iasp_exclude import (
    IASP_SAFE_DOC_TOKENS,
    _IASP_TOKENS,
    _normalize_ws,
    detect_iasp_mandant_invoice,
    detect_iasp_related,
)


def _collect_doc_text(atts: list[MailStageAttachment]) -> str:
    parts = []
    for a in atts:
        if a.ocr_text and str(a.ocr_text).strip():
            parts.append(str(a.ocr_text).strip())
        ef_text = ((a.extracted_features or {}).get("invoices_text_original") or "").strip()
        if ef_text:
            parts.append(ef_text)
    return "\n".join(parts)


def _token_hit(blob: str, tokens: tuple[str, ...]) -> str | None:
    norm = _normalize_ws(blob)
    for tok in tokens:
        if tok in norm:
            return tok
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit IASP detection rate")
    parser.add_argument("--verbose", "-v", action="store_true", help="Show per-item detail")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        items = db.execute(
            select(MailStageItem).where(MailStageItem.deleted_at.is_(None))
        ).scalars().all()

        total = len(items)
        detected = 0
        mandant_invoice = 0
        missed = 0
        signal_sources: dict[str, int] = {
            "subject": 0,
            "body": 0,
            "filename": 0,
            "ocr_text": 0,
            "extracted_features": 0,
        }

        for item in items:
            atts = db.execute(
                select(MailStageAttachment).where(
                    MailStageAttachment.mail_stage_item_id == item.id,
                    MailStageAttachment.deleted_at.is_(None),
                )
            ).scalars().all()

            fnames = [a.attachment_name for a in atts if getattr(a, "attachment_name", None)]
            doc_text = _collect_doc_text(atts)

            is_iasp = detect_iasp_related(
                item.subject, item.body_text or item.body_preview,
                attachment_filenames=fnames,
                document_text=doc_text or None,
            )

            if is_iasp:
                detected += 1

                is_mandant = detect_iasp_mandant_invoice(
                    item.subject, item.body_text or item.body_preview,
                    document_text=doc_text or None,
                )
                if is_mandant:
                    mandant_invoice += 1

                if _token_hit(item.subject or "", _IASP_TOKENS):
                    signal_sources["subject"] += 1
                if _token_hit(item.body_text or item.body_preview or "", _IASP_TOKENS):
                    signal_sources["body"] += 1
                if fnames and _token_hit(" ".join(fnames), _IASP_TOKENS):
                    signal_sources["filename"] += 1
                ocr_parts = [str(a.ocr_text).strip() for a in atts if a.ocr_text and str(a.ocr_text).strip()]
                if ocr_parts and _token_hit("\n".join(ocr_parts), _IASP_TOKENS):
                    signal_sources["ocr_text"] += 1
                ef_parts = [((a.extracted_features or {}).get("invoices_text_original") or "").strip() for a in atts]
                ef_parts = [p for p in ef_parts if p]
                if ef_parts and _token_hit("\n".join(ef_parts), _IASP_TOKENS):
                    signal_sources["extracted_features"] += 1

                if args.verbose:
                    tag = " [MANDANT-INV]" if is_mandant else ""
                    print(f"  DETECTED{tag}: {item.id} | {item.subject}")
            else:
                all_text = _normalize_ws(
                    f"{item.subject or ''}\n{item.body_text or ''}\n"
                    f"{' '.join(fnames)}\n{doc_text}"
                )
                safe_hit = any(tok in all_text for tok in IASP_SAFE_DOC_TOKENS)
                if safe_hit:
                    missed += 1
                    if args.verbose:
                        hit = _token_hit(all_text, IASP_SAFE_DOC_TOKENS)
                        print(f"  MISSED: {item.id} | {item.subject} | safe-token={hit}")

        pct = (detected / total * 100) if total else 0
        print(f"\n{'='*60}")
        print(f"IASP Detection Audit")
        print(f"{'='*60}")
        print(f"Total stage items scanned:      {total}")
        print(f"Items detected as IASP:         {detected} ({pct:.1f}%)")
        print(f"  of which Mandant-Invoice:     {mandant_invoice}")
        print(f"  pure IASP (exclude):          {detected - mandant_invoice}")
        print(f"Items with safe-tokens missed:  {missed}")
        print(f"\nSignal sources (among detected):")
        for src, count in signal_sources.items():
            print(f"  {src:25s}: {count}")
        print(f"{'='*60}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
