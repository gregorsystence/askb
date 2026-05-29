#!/usr/bin/env python3
"""Diagnose payment matching failures — dry-run report only."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.models.finanzen import AccountPayment, PaymentsStageItem
from app.services.iban_utils import normalize_iban
from app.services.matchers.payment_bool import (
    PaymentContext,
    _extract_invoice_refs,
    _invoice_candidate_confirmed,
    _invoice_entity_from_row,
    evaluate_payment,
)
from app.models.document_invoice import DocumentInvoice
from app.services.payment_posting_match import resolve_posting_account_suggestion
from app.services.payment_stage_matching_contract import read_entscheidung
from app.services.payments_stage import (
    _resolve_context_own_iban,
    sync_payment_account_holder,
    sync_payment_own_iban,
)


def _build_ctx(db, item) -> PaymentContext:
    entscheidung = read_entscheidung(item) if isinstance(item, PaymentsStageItem) else _entscheidung_from_payment(item)
    if isinstance(item, PaymentsStageItem):
        sync_payment_own_iban(db, item)
        sync_payment_account_holder(db, item)
    manual = bool(entscheidung.get("manual_override"))
    return PaymentContext(
        counterparty_name=getattr(item, "counterparty_name", None),
        counterparty_iban=getattr(item, "counterparty_iban", None),
        counterparty_bic=getattr(item, "counterparty_bic", None),
        direction=getattr(item, "direction", None),
        purpose=getattr(item, "purpose", None),
        bb_payload=getattr(item, "bb_payload", None),
        own_iban=getattr(item, "own_iban", None)
        or (_resolve_context_own_iban(db, item) if isinstance(item, PaymentsStageItem) else None),
        queue_id=getattr(item, "queue_id", None) if isinstance(item, PaymentsStageItem) else None,
        account_holder_name=getattr(item, "account_holder_name", None),
        entity_kind_override=getattr(item, "entity_kind", None) if manual else None,
        entity_id_override=getattr(item, "entity_id", None) if manual else None,
        bank_account_id_override=getattr(item, "bank_account_id", None),
        invoice_id_override=getattr(item, "invoice_id", None),
        existing_entscheidung=entscheidung,
        bb_posting_account_override=getattr(item, "bb_posting_account", None)
        if entscheidung.get("manual_posting_override")
        else None,
        bb_posting_account_manual_override=bool(entscheidung.get("manual_posting_override")),
    )


def _entscheidung_from_payment(row: AccountPayment) -> dict:
    mr = getattr(row, "matching_reasons", None) or {}
    if not isinstance(mr, dict):
        return {}
    return dict(mr.get("entscheidung") or mr)


def _detect_iban_invoice_entity_mismatch(
    db,
    *,
    purpose: str | None,
    counterparty_iban: str | None,
    entity_kind: str | None,
    entity_id,
) -> dict | None:
    """IBAN 100% entity + purpose invoice ref points elsewhere without IBAN on invoice."""
    iban = normalize_iban(counterparty_iban)
    if not iban or not entity_kind or not entity_id:
        return None
    refs = _extract_invoice_refs(purpose)
    if not refs:
        return None
    for ref in refs[:5]:
        ref_norm = str(ref or "").strip()
        if len(ref_norm) < 3:
            continue
        rows = db.execute(
            select(DocumentInvoice).where(
                DocumentInvoice.deleted_at.is_(None),
                func.lower(func.trim(DocumentInvoice.invoice_nr)) == ref_norm.lower(),
            ).limit(5)
        ).scalars().all()
        for row in rows:
            inv_kind, inv_eid, inv_label = _invoice_entity_from_row(db, row)
            if not inv_kind or not inv_eid:
                continue
            if str(inv_kind) == str(entity_kind) and str(inv_eid) == str(entity_id):
                continue
            if _invoice_candidate_confirmed(
                db,
                row,
                counterparty_iban=iban,
                entity_kind=entity_kind,
                entity_id=entity_id,
            ):
                continue
            return {
                "purpose_ref": ref_norm,
                "iban_entity": {"kind": entity_kind, "id": str(entity_id)},
                "invoice_entity": {"kind": inv_kind, "id": str(inv_eid), "label": inv_label},
                "iban_in_invoice_text": False,
            }
    return None


def _audit_row(db, item, *, row_kind: str) -> dict | None:
    entscheidung = (
        read_entscheidung(item)
        if isinstance(item, PaymentsStageItem)
        else _entscheidung_from_payment(item)
    )
    if entscheidung.get("manual_override") or entscheidung.get("manual_posting_override"):
        return None

    before_entity = (getattr(item, "entity_kind", None), str(getattr(item, "entity_id", None) or ""))
    before_posting = str(getattr(item, "bb_posting_account", None) or "")
    before_source = entscheidung.get("bb_posting_account_source")

    ctx = _build_ctx(db, item)
    decision = evaluate_payment(ctx, db)
    after_entity = (decision.entity_kind, str(decision.entity_id or ""))
    after_posting = str(decision.bb_posting_account or "")

    buckets: list[str] = []
    counterparty = str(getattr(item, "counterparty_name", None) or "").lower()
    purpose = str(getattr(item, "purpose", None) or "").lower()

    if before_posting and after_posting and before_posting != after_posting:
        buckets.append("posting_repair_drift")

    if ("mopla" in counterparty or "mo.pla" in counterparty or "mopla" in purpose) and after_posting != "4673":
        buckets.append("entity_posting_mismatch")

    if decision.entity_kind == "subunternehmer" and after_posting == "3123" and (
        "mopla" in counterparty or "d-ticket" in purpose
    ):
        buckets.append("wrong_sub_3123")

    if decision.matching_status == "needs_review" and getattr(item, "matching_status", None) == "matched":
        buckets.append("needs_review_committed" if row_kind == "committed" else "needs_review_stage")

    if getattr(item, "account_holder_name", None) and getattr(item, "counterparty_name", None):
        holder = str(item.account_holder_name).strip().lower()
        cp = str(item.counterparty_name).strip().lower()
        if holder and cp and holder != cp:
            buckets.append("csv_bb_counterparty_divergence")

    if not getattr(item, "own_bank_account_id", None) and not decision.own_bank_account_id:
        buckets.append("house_bank_unresolved")

    if decision.invoice_entity_conflict:
        buckets.append("invoice_entity_conflict")

    iban_mismatch_detail = None
    if (
        decision.match_source == "counterparty_iban"
        and float(decision.match_score or 0) >= 1.0
        and decision.entity_kind
        and decision.entity_id
    ):
        iban_mismatch_detail = _detect_iban_invoice_entity_mismatch(
            db,
            purpose=getattr(item, "purpose", None),
            counterparty_iban=getattr(item, "counterparty_iban", None),
            entity_kind=decision.entity_kind,
            entity_id=decision.entity_id,
        )
        inv_cands = (decision.abgleich or {}).get("invoice_candidates") or []
        if iban_mismatch_detail or (
            inv_cands and str(inv_cands[0].get("id")) != str(decision.entity_id or "")
        ):
            buckets.append("iban_invoice_entity_mismatch")

    if entscheidung.get("invoice_entity_conflict") and not decision.invoice_entity_conflict:
        buckets.append("stale_invoice_entity_conflict")

    if "multiple_entity_candidates" in (decision.blocking_reasons or []):
        buckets.append("multiple_entity_candidates")

    if not buckets and before_entity == after_entity and before_posting == after_posting:
        return None

    entry = {
        "id": str(getattr(item, "id", "")),
        "kind": row_kind,
        "booking_date": str(getattr(item, "booking_date", None) or ""),
        "counterparty": getattr(item, "counterparty_name", None),
        "buckets": buckets or ["matcher_delta"],
        "before_entity": before_entity,
        "after_entity": after_entity,
        "before_posting": before_posting,
        "after_posting": after_posting,
        "before_posting_source": before_source,
        "after_posting_source": decision.bb_posting_account_source,
        "match_source": decision.match_source,
    }
    if iban_mismatch_detail:
        entry["iban_invoice_mismatch"] = iban_mismatch_detail
    return entry


def run_audit(*, stage_only: bool, committed_only: bool) -> dict:
    db = SessionLocal()
    try:
        samples: list[dict] = []
        bucket_counts: Counter[str] = Counter()

        if not committed_only:
            stage_rows = db.execute(
                select(PaymentsStageItem).where(PaymentsStageItem.deleted_at.is_(None))
            ).scalars().all()
            for row in stage_rows:
                entry = _audit_row(db, row, row_kind="stage")
                if entry:
                    for b in entry["buckets"]:
                        bucket_counts[b] += 1
                    if len(samples) < 100:
                        samples.append(entry)

        if not stage_only:
            committed_rows = db.execute(
                select(AccountPayment).where(AccountPayment.deleted_at.is_(None))
            ).scalars().all()
            for row in committed_rows:
                entry = _audit_row(db, row, row_kind="committed")
                if entry:
                    for b in entry["buckets"]:
                        bucket_counts[b] += 1
                    if len(samples) < 100:
                        samples.append(entry)

        top_buckets = [{"bucket": k, "count": v} for k, v in bucket_counts.most_common(10)]
        return {
            "generated_at": datetime.now(UTC).isoformat(),
            "dry_run": True,
            "bucket_counts": dict(bucket_counts),
            "top_buckets": top_buckets,
            "sample_rows": samples,
            "total_flagged": sum(bucket_counts.values()),
        }
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Payment matching audit (diagnose only)")
    parser.add_argument("--stage-only", action="store_true")
    parser.add_argument("--committed-only", action="store_true")
    parser.add_argument(
        "--output",
        default=str(ROOT / "scripts" / "output" / "payments_matching_audit.json"),
    )
    args = parser.parse_args()

    report = run_audit(stage_only=args.stage_only, committed_only=args.committed_only)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"output": str(out_path), "top_buckets": report["top_buckets"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
