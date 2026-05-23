#!/usr/bin/env python3
"""Backfill invoice_correct flags on existing documents_invoices rows."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document_invoice import DocumentInvoice
from app.services import invoice_commit_resolution


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--report", default="/tmp/backfill_invoice_correctness_report.json")
    args = parser.parse_args()

    db = SessionLocal()
    report = {"updated": [], "skipped": 0}
    try:
        rows = db.execute(select(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None))).scalars().all()
        for row in rows:
            before = bool(row.invoice_correct)
            recomputed = invoice_commit_resolution.recompute_invoice_correctness(db, invoice_id=row.id)
            if recomputed is None:
                report["skipped"] += 1
                continue
            after = bool(recomputed.invoice_correct)
            if before != after:
                report["updated"].append(
                    {
                        "id": str(row.id),
                        "invoice_nr": row.invoice_nr,
                        "before": before,
                        "after": after,
                        "reason": recomputed.invoice_correct_reason,
                    }
                )
        if args.apply:
            db.commit()
        else:
            db.rollback()
        Path(args.report).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps({"candidates": len(report["updated"]), "apply": args.apply, "report": args.report}))
    finally:
        db.close()


if __name__ == "__main__":
    main()
