#!/usr/bin/env python3
"""Import bank CSV files into payments_csv_reference and match/enrich payments_to_classify."""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.finanzen.payments.csv_profiles import parse_csv_file, preflight_file
from app.finanzen.payments.csv_reference_match import (
    MATCH_AUTO_ENRICH_THRESHOLD,
    apply_match_result,
    enrich_queue_from_reference,
    find_queue_match,
    queue_iban_stats,
)
from app.models.finanzen import PaymentsCsvReference

DEFAULT_DIR = ROOT.parent / "datastore" / "import_payments"


def _parsed_to_model(parsed, *, import_batch_id: str, source_filename: str) -> PaymentsCsvReference:
    return PaymentsCsvReference(
        id=uuid.uuid4(),
        import_batch_id=import_batch_id,
        source_filename=source_filename,
        source_bank_profile=parsed.source_bank_profile,
        csv_row_no=parsed.csv_row_no,
        row_fingerprint=parsed.row_fingerprint,
        booking_date=parsed.booking_date,
        value_date=parsed.value_date,
        amount=parsed.amount,
        signed_amount=parsed.signed_amount,
        currency=parsed.currency,
        direction=parsed.direction,
        counterparty_name=parsed.counterparty_name,
        counterparty_iban=parsed.counterparty_iban,
        counterparty_bic=parsed.counterparty_bic,
        account_holder_name=parsed.account_holder_name,
        own_iban=parsed.own_iban,
        own_account_label=parsed.own_account_label,
        purpose=parsed.purpose,
        transaction_type=parsed.transaction_type,
        customer_reference=parsed.customer_reference,
        creditor_id=parsed.creditor_id,
        mandate_reference=parsed.mandate_reference,
        raw_csv_row=parsed.raw_csv_row,
        column_mapping=parsed.column_mapping,
        match_status="unmatched",
    )


def run_preflight(csv_dir: Path) -> dict:
    files = sorted(csv_dir.glob("*.csv"))
    report = {"files": [], "totals": {"rows": 0, "iban_present": 0}}
    print("=== payments_csv_reference Preflight ===")
    for path in files:
        pf = preflight_file(path)
        report["files"].append(
            {
                "filename": pf.filename,
                "profile": pf.profile,
                "rows": pf.row_count,
                "iban_present": pf.iban_present,
                "column_mapping": pf.column_mapping,
                "import_meta": pf.import_meta,
                "warnings": pf.warnings,
            }
        )
        report["totals"]["rows"] += pf.row_count
        report["totals"]["iban_present"] += pf.iban_present
        warn = f" warnings={pf.warnings}" if pf.warnings else ""
        print(
            f"{pf.filename:40} profile={pf.profile:4} rows={pf.row_count:4} "
            f"iban={pf.iban_present}/{pf.row_count}{warn}"
        )
        for field, src in pf.column_mapping.items():
            print(f"  {field:22} <- {src}")
    print(f"TOTAL rows={report['totals']['rows']} iban_rows={report['totals']['iban_present']}")
    return report


def run_apply(csv_dir: Path, *, import_batch_id: str | None, report_path: Path | None) -> dict:
    files = sorted(csv_dir.glob("*.csv"))
    batch_id = import_batch_id or f"csv_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}"

    stats_before = {"queue": {}}
    summary = {
        "import_batch_id": batch_id,
        "files": [],
        "ingested": 0,
        "duplicates": 0,
        "matched": 0,
        "enriched": 0,
        "review": 0,
        "unmatched": 0,
        "conflicts": 0,
        "examples": {"conflicts": [], "unmatched": []},
    }

    with SessionLocal() as db:
        stats_before["queue"] = queue_iban_stats(db)

        existing_fps = set(
            db.execute(
                select(PaymentsCsvReference.row_fingerprint).where(
                    PaymentsCsvReference.import_batch_id == batch_id
                )
            ).scalars().all()
        )
        seen_fps: set[str] = set(existing_fps)
        matched_queue_ids: set = set()

        print("=== payments_csv_reference Import ===")
        for path in files:
            parsed_rows = parse_csv_file(path)
            file_iban = sum(1 for r in parsed_rows if r.counterparty_iban)
            ingested = 0
            dup = 0
            for parsed in parsed_rows:
                if parsed.row_fingerprint in seen_fps:
                    dup += 1
                    continue
                seen_fps.add(parsed.row_fingerprint)
                db.add(_parsed_to_model(parsed, import_batch_id=batch_id, source_filename=path.name))
                ingested += 1
            summary["ingested"] += ingested
            summary["duplicates"] += dup
            summary["files"].append(
                {
                    "filename": path.name,
                    "profile": parsed_rows[0].source_bank_profile if parsed_rows else "unknown",
                    "rows": len(parsed_rows),
                    "iban_present": file_iban,
                    "ingested": ingested,
                    "duplicates_skipped": dup,
                }
            )
            print(
                f"{path.name:40} profile={parsed_rows[0].source_bank_profile if parsed_rows else '?':4} "
                f"rows={len(parsed_rows)} iban={file_iban}/{len(parsed_rows)} ingested={ingested} dup={dup}"
            )
        db.commit()

        refs = db.execute(
            select(PaymentsCsvReference).where(PaymentsCsvReference.import_batch_id == batch_id)
        ).scalars().all()

        print("\n=== Match gegen payments_to_classify ===")
        for ref in refs:
            queue, method, confidence, notes = find_queue_match(db, ref, exclude_ids=matched_queue_ids)
            apply_match_result(ref, queue, method, confidence, notes)

            if confidence and confidence >= MATCH_AUTO_ENRICH_THRESHOLD and queue:
                summary["matched"] += 1
                ok, note = enrich_queue_from_reference(db, ref, queue)
                if ok:
                    summary["enriched"] += 1
                    matched_queue_ids.add(queue.id)
                else:
                    summary["conflicts"] += 1
                    if len(summary["examples"]["conflicts"]) < 5:
                        summary["examples"]["conflicts"].append(
                            {"file": ref.source_filename, "row": ref.csv_row_no, "note": note}
                        )
            elif confidence and confidence >= Decimal("0.70"):
                summary["review"] += 1
                if ref.match_status == "conflict":
                    summary["conflicts"] += 1
            else:
                summary["unmatched"] += 1
                if len(summary["examples"]["unmatched"]) < 5:
                    summary["examples"]["unmatched"].append(
                        {
                            "file": ref.source_filename,
                            "row": ref.csv_row_no,
                            "date": ref.booking_date.isoformat() if ref.booking_date else None,
                            "amount": str(ref.amount),
                            "name": ref.counterparty_name,
                        }
                    )

        db.commit()
        stats_after = queue_iban_stats(db)
        summary["queue_iban_before"] = stats_before["queue"]
        summary["queue_iban_after"] = stats_after

        print(f"matched (>={MATCH_AUTO_ENRICH_THRESHOLD}): {summary['matched']} enriched={summary['enriched']}")
        print(f"review (0.70-0.94):       {summary['review']}")
        print(f"unmatched csv:            {summary['unmatched']}")
        print(f"conflicts:                {summary['conflicts']}")
        print(
            f"queue IBAN: before {stats_before['queue'].get('with_iban', 0)}/"
            f"{stats_before['queue'].get('total', 0)} "
            f"after {stats_after.get('with_iban', 0)}/{stats_after.get('total', 0)}"
        )

    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
        print(f"\nReport: {report_path}")

    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Import bank CSV → payments_csv_reference")
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR, help="Directory with *.csv files")
    parser.add_argument("--preflight", action="store_true", help="Parse + mapping report only")
    parser.add_argument("--apply", action="store_true", help="Import, match, enrich")
    parser.add_argument("--batch-id", type=str, default=None, help="Import batch id")
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="JSON report path (default: <dir>/reports/import_<batch>.json)",
    )
    args = parser.parse_args()

    if not args.dir.is_dir():
        print(f"ERROR: directory not found: {args.dir}", file=sys.stderr)
        return 1

    if args.preflight or not args.apply:
        run_preflight(args.dir)
        if not args.apply:
            return 0

    batch_id = args.batch_id or f"csv_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}"
    report_path = args.report or (args.dir / "reports" / f"import_{batch_id}.json")
    run_apply(args.dir, import_batch_id=batch_id, report_path=report_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
