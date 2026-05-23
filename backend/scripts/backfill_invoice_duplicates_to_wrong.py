#!/usr/bin/env python3
"""Backfill duplicate invoice groups into documents_invoices_wrong (dry-run default)."""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document_invoice import DocumentInvoice
from app.services import document_invoices
from app.services import document_invoices_wrong
from app.services.matchers.invoice_duplicate_bool import build_group_key, evaluate_duplicate_group


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--report", default="/tmp/backfill_invoice_duplicates_report.json")
    args = parser.parse_args()

    db = SessionLocal()
    groups: dict[str, list[DocumentInvoice]] = defaultdict(list)
    try:
        rows = db.execute(select(DocumentInvoice).where(DocumentInvoice.deleted_at.is_(None))).scalars().all()
        for row in rows:
            key = build_group_key(
                sender_type=row.sender_type,
                sender_reference_id=row.sender_reference_id,
                invoice_nr=row.invoice_nr,
            )
            if key:
                groups[key].append(row)

        report = {"groups": [], "applied": 0, "skipped_booked": 0}
        for key, members in groups.items():
            hashes = {str(m.content_hash or "") for m in members}
            if len(hashes) < 2:
                continue
            candidates = [
                {
                    "attachment_id": str(m.id),
                    "sender_type": m.sender_type,
                    "sender_reference_id": m.sender_reference_id,
                    "invoice_nr": m.invoice_nr,
                    "received_at": m.created_at.isoformat() if m.created_at else None,
                    "value_gross_euro": float(m.value_gross_euro) if m.value_gross_euro is not None else None,
                    "invoice_date": m.invoice_date.isoformat() if m.invoice_date else None,
                    "content_hash": m.content_hash,
                    "row_id": str(m.id),
                }
                for m in members
            ]
            decision = evaluate_duplicate_group(candidates)
            final_id = decision.accepted_fields.get("final_attachment_id")
            entry = {
                "group_key": key,
                "final_attachment_id": final_id,
                "members": [str(m.id) for m in members],
                "resolution_role": decision.accepted_fields.get("invoice_resolution_role"),
            }
            report["groups"].append(entry)
            if not args.apply:
                continue
            for row in members:
                if str(row.id) == str(final_id):
                    continue
                if row.is_booked or row.bb_present:
                    report["skipped_booked"] += 1
                    row.invoice_correct = False
                    row.invoice_correct_reason = "duplicate_superseded"
                    continue
                moved = document_invoices_wrong.move_invoice_to_wrong(
                    db,
                    invoice_row=row,
                    reason="duplicate_superseded",
                    source="auto_duplicate",
                    superseded_by_invoice_id=None,
                )
                if moved is not None:
                    report["applied"] += 1
        if args.apply:
            db.commit()
        Path(args.report).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps({"groups": len(report["groups"]), "applied": report["applied"], "report": args.report}))
    finally:
        db.close()


if __name__ == "__main__":
    main()
