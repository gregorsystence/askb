"""Backfill invoice_date for existing documents_invoices rows.

Strategy:
    1. Select invoice rows with invoice_date IS NULL.
    2. For each row, gather text evidence from invoice_text_german /
       invoices_text_original / associated Document.ocr_text.
    3. Run :func:`app.services.matchers.invoice_bool.extract_invoice_date_with_evidence`
       to derive a deterministic invoice_date.
    4. Persist only when the derived value's confidence >= threshold.
    5. Print a summary report ``updated`` / ``skipped`` / ``ambiguous`` /
       ``no_text`` and a JSON dump for offline review.

Usage:
    PYTHONPATH=/root/askb/backend python scripts/backfill_invoice_date.py [--apply] [--limit N]

Without ``--apply`` the script runs read-only (dry run).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document import Document
from app.models.document_invoice import DocumentInvoice
from app.services.matchers.invoice_bool import extract_invoice_date_with_evidence

CONFIDENCE_THRESHOLD = 0.65


def _gather_text(db, row: DocumentInvoice) -> str:
    parts: list[str] = []
    if getattr(row, "invoice_text_german", None):
        parts.append(str(row.invoice_text_german))
    if getattr(row, "invoices_text_original", None):
        parts.append(str(row.invoices_text_original))
    if row.document_id:
        doc = db.get(Document, row.document_id)
        if doc and getattr(doc, "ocr_text", None):
            parts.append(str(doc.ocr_text))
    return "\n".join(p for p in parts if p)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Persist changes (default dry-run).")
    parser.add_argument("--limit", type=int, default=2000, help="Maximum rows to scan.")
    parser.add_argument("--threshold", type=float, default=CONFIDENCE_THRESHOLD)
    args = parser.parse_args()

    db = SessionLocal()
    try:
        rows = db.execute(
            select(DocumentInvoice)
            .where(
                DocumentInvoice.deleted_at.is_(None),
                DocumentInvoice.invoice_date.is_(None),
            )
            .limit(args.limit)
        ).scalars().all()
        report = {
            "generated_at": datetime.now(UTC).isoformat(),
            "apply": bool(args.apply),
            "threshold": float(args.threshold),
            "scanned": len(rows),
            "updated": 0,
            "skipped_low_confidence": 0,
            "skipped_no_text": 0,
            "skipped_not_found": 0,
            "ambiguous_taken": 0,
            "samples": [],
        }
        for row in rows:
            text = _gather_text(db, row)
            if not text.strip():
                report["skipped_no_text"] += 1
                continue
            evidence = extract_invoice_date_with_evidence(text)
            value = evidence.get("value")
            confidence = float(evidence.get("confidence") or 0.0)
            ambiguous = bool(evidence.get("ambiguous"))
            if not value:
                report["skipped_not_found"] += 1
                continue
            if confidence < args.threshold:
                report["skipped_low_confidence"] += 1
                continue
            if ambiguous:
                report["ambiguous_taken"] += 1
            if args.apply:
                row.invoice_date = datetime.fromisoformat(value).date()
            report["updated"] += 1
            if len(report["samples"]) < 20:
                report["samples"].append(
                    {
                        "invoice_id": str(row.id),
                        "value": value,
                        "source": evidence.get("source"),
                        "confidence": confidence,
                        "reason_code": evidence.get("reason_code"),
                        "ambiguous": ambiguous,
                    }
                )
        if args.apply:
            db.commit()
        out_dir = Path(__file__).resolve().parent / "output"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / "backfill_invoice_date_latest.json"
        out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
