#!/usr/bin/env python3
"""READ-ONLY dry-run report for the duplicate "Robert Ciesla" contractor rows (#12).

This script performs NO writes. It:
  1) finds all contractor rows matching Robert Ciesla / Ciesla Robert,
  2) inventories every reference to each row across FK / polymorphic / string-UUID tables,
  3) proposes a canonical row + a repoint / soft-delete plan.

Actual merge execution requires separate, explicit approval (see merge_contractor_ronny_peitzsch.py
for the write pattern). Run:

  PYTHONPATH=/root/askb/backend python backend/scripts/merge_contractor_robert_ciesla_dryrun.py
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import or_, select, text

from app.core.db import SessionLocal
from app.models.contractor import Contractor

# Tables to inspect. Columns are auto-discovered; the prober matches whichever reference columns
# each table actually has (owner_kind/owner_id, contractor_id, sender_reference_id, etc.).
_CANDIDATE_TABLES = [
    "documents",
    "documents_invoices",
    "documents_invoices_wrong",
    "documents_timesheets",
    "documents_orders",
    "documents_contracts",
    "documents_suscheine",
    "contractor_contacts",
    "contractor_document_requirements",
    "billing_run_results",
    "customer_timesheet_entries",
    "subcontractor_invoice_entries",
    "banking_accounts",
    "banking_account_payments",
    "entity_emails",
    "entity_email_match_patterns",
    "file_storage",
    "import_items",
    "invoice_learning_memory",
    "payments_stage_items",
    "mail_stage_items",
    "documents_email_matches",
]

_OWNER_KIND_VALUES = ("contractor", "subunternehmer")
_OWNER_COLS = [("owner_kind", "owner_id"), ("entity_kind", "entity_id"), ("sender_type", "sender_reference_id")]
_UUID_COLS = ("contractor_id", "subcontractor_id")
_STR_COLS = ("sender_reference_id", "prematch_entity_id", "entity_id", "owner_id", "reference_id")


def _norm_name_token(value: str | None) -> str:
    return str(value or "").lower().replace("ś", "s").replace("ć", "c").strip()


def _table_columns(db, table: str) -> set[str]:
    rows = db.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = :t"
        ),
        {"t": table},
    ).all()
    return {r[0] for r in rows}


def _col_type(db, table: str, column: str) -> str:
    row = db.execute(
        text(
            "SELECT data_type FROM information_schema.columns "
            "WHERE table_schema='public' AND table_name=:t AND column_name=:c"
        ),
        {"t": table, "c": column},
    ).first()
    return str(row[0]) if row else ""


def _count(db, sql: str, params: dict, label: str = "") -> int:
    try:
        return int(db.execute(text(sql), params).scalar() or 0)
    except Exception as exc:  # pragma: no cover - defensive, read-only
        db.rollback()  # recover the aborted transaction so later probes still run
        print(f"      ! query skipped {label} ({exc.__class__.__name__})")
        return 0


def _references_for(db, table: str, cid) -> list[tuple[str, int]]:
    cols = _table_columns(db, table)
    if not cols:
        return []
    cid_str = str(cid)
    hits: list[tuple[str, int]] = []

    kinds_sql = ", ".join(f"'{k}'" for k in _OWNER_KIND_VALUES)  # safe constants, not user input
    for kind_col, id_col in _OWNER_COLS:
        if kind_col in cols and id_col in cols:
            id_type = _col_type(db, table, id_col)
            cast = "::text" if id_type == "uuid" else ""
            n = _count(
                db,
                f"SELECT count(*) FROM {table} WHERE lower({kind_col}::text) IN ({kinds_sql}) AND {id_col}{cast} = :cid",
                {"cid": cid_str},
                label=f"{table}.{kind_col}/{id_col}",
            )
            if n:
                hits.append((f"{kind_col}/{id_col}", n))

    for col in _UUID_COLS:
        if col in cols:
            n = _count(db, f"SELECT count(*) FROM {table} WHERE {col} = :cid", {"cid": cid}, label=f"{table}.{col}")
            if n:
                hits.append((col, n))

    for col in _STR_COLS:
        if col in cols and col not in {"owner_id", "entity_id"}:  # owner_id/entity_id handled above
            id_type = _col_type(db, table, col)
            cast = "::text" if id_type == "uuid" else ""
            n = _count(
                db,
                f"SELECT count(*) FROM {table} WHERE {col}{cast} = :cid",
                {"cid": cid_str},
                label=f"{table}.{col}",
            )
            if n:
                hits.append((col, n))
    return hits


def _completeness_score(c: Contractor) -> int:
    fields = [
        c.contractor_company, c.contractor_email, c.contractor_phone, c.contractor_street,
        c.contractor_house_number, c.contractor_postal_code, c.contractor_city,
        c.contractor_tax_id_pl_nip, c.contractor_contract_nr_germany, c.contractor_contract_nr_poland,
    ]
    return sum(1 for f in fields if str(f or "").strip())


def main() -> int:
    db = SessionLocal()
    try:
        rows = db.execute(
            select(Contractor).where(
                Contractor.deleted_at.is_(None),
                or_(
                    Contractor.contractor_name.ilike("%ciesla%"),
                    Contractor.contractor_name.ilike("%cieśla%"),
                    Contractor.contractor_first_name.ilike("%robert%"),
                    Contractor.contractor_company.ilike("%ciesla%"),
                ),
            )
        ).scalars().all()
        # Narrow to actual Robert Ciesla (first_name Robert + Ciesla/Cieśla surname/company).
        candidates = [
            c
            for c in rows
            if "robert" in _norm_name_token(c.contractor_first_name)
            and "ciesla"
            in (
                _norm_name_token(c.contractor_name)
                + " "
                + _norm_name_token(c.contractor_company)
            )
        ]

        print("=" * 78)
        print("READ-ONLY DRY-RUN: Robert Ciesla contractor de-duplication (#12)")
        print("=" * 78)
        print(f"matched contractor rows: {len(candidates)}\n")

        if not candidates:
            print("No Robert Ciesla contractor rows found — nothing to merge.")
            return 0

        ref_totals: dict[str, dict[str, int]] = {}
        for c in candidates:
            print("-" * 78)
            print(f"contractor_id : {c.id}")
            print(f"name          : {c.contractor_name!r}  first={c.contractor_first_name!r}")
            print(f"company       : {c.contractor_company!r}")
            print(f"email         : {c.contractor_email!r}  phone={c.contractor_phone!r}")
            print(
                "address       : "
                f"{c.contractor_street!r} {c.contractor_house_number!r}, "
                f"{c.contractor_postal_code!r} {c.contractor_city!r} {c.contractor_country!r}"
            )
            print(f"nip           : {c.contractor_tax_id_pl_nip!r}")
            print(f"contract_de/pl: {c.contractor_contract_nr_germany!r} / {c.contractor_contract_nr_poland!r}")
            print(f"active        : {c.contractor_active}  created={c.created_at}")
            print(f"completeness  : {_completeness_score(c)} populated fields")

            totals: dict[str, int] = {}
            for table in _CANDIDATE_TABLES:
                hits = _references_for(db, table, c.id)
                for col, n in hits:
                    totals[f"{table}.{col}"] = n
            ref_totals[str(c.id)] = totals
            if totals:
                print("references:")
                for key, n in sorted(totals.items()):
                    print(f"    {key:<55} {n}")
            else:
                print("references: (none found)")

        print("\n" + "=" * 78)
        print("PROPOSED CANONICAL ROW")
        print("=" * 78)
        # Prefer the row with the most references; tie-break by data completeness, then oldest.
        def _rank(c: Contractor) -> tuple[int, int, float]:
            ref_count = sum(ref_totals.get(str(c.id), {}).values())
            return (ref_count, _completeness_score(c), -c.created_at.timestamp())

        canonical = sorted(candidates, key=_rank, reverse=True)[0]
        duplicates = [c for c in candidates if c.id != canonical.id]
        print(f"canonical_id   : {canonical.id}")
        print(f"canonical_name : {canonical.contractor_name} {canonical.contractor_first_name or ''}".strip())
        print(f"canonical_refs : {sum(ref_totals.get(str(canonical.id), {}).values())}")
        print(f"duplicate_ids  : {[str(c.id) for c in duplicates] or '(none — only one row found)'}")

        print("\n" + "=" * 78)
        print("PROPOSED REPOINT / SOFT-DELETE PLAN (NOT EXECUTED)")
        print("=" * 78)
        if not duplicates:
            print("Only one Robert Ciesla row present; no merge required.")
        for dup in duplicates:
            print(f"\n-- duplicate {dup.id} -> canonical {canonical.id}")
            dup_refs = ref_totals.get(str(dup.id), {})
            if not dup_refs:
                print("    (no references; safe to soft-delete after confirmation)")
            for key, n in sorted(dup_refs.items()):
                table, col = key.split(".", 1)
                if "billing_run_results" in table:
                    print(f"    REPOINT {key} ({n}) -> canonical  [RESTRICT FK: must repoint before delete]")
                else:
                    print(f"    REPOINT {key} ({n}) -> canonical")
            print(f"    THEN soft-delete contractor {dup.id} (set deleted_at)")

        print("\nNOTE: This was a READ-ONLY dry-run. No rows were modified.")
        print("Approve the canonical choice + repoint plan before running an execution script.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
