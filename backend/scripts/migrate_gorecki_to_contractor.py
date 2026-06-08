#!/usr/bin/env python3
"""Gorecki entity migration: merge orphaned duplicate contractor row + clean lieferant refs.

Background
----------
Robert Gorecki (email: tax.gryfow@gmail.com) was originally a Lieferant and has since
been moved to Subunternehmer.  The migration left two contractor rows:

  - b3f19e0b  contractor_name='Robert', contractor_first_name='Gorecki'  (name SWAPPED, orphan)
  - 0c7bf875  contractor_name='Gorecki', contractor_first_name='Robert'  (correct, canonical)

This script:
  1. Identifies both rows and the canonical one (the one with actual FK references).
  2. Re-points any references to the orphan → canonical across all FK tables.
  3. Soft-deletes the orphan contractor row.
  4. Scans all FK tables for any residual supplier/lieferant references by email.
  5. In --apply mode: commits all changes; in --dry-run mode (default): reports only.

Usage:
    # dry-run (default, no writes)
    .venv/bin/python scripts/migrate_gorecki_to_contractor.py

    # apply
    .venv/bin/python scripts/migrate_gorecki_to_contractor.py --apply
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import text

from app.core.db import SessionLocal

# ─── Known UUIDs ────────────────────────────────────────────────────────────
GORECKI_EMAIL = "tax.gryfow@gmail.com"

# canonical: correct name order, holds actual document/email match references
CANONICAL_ID = "0c7bf875-536f-476b-aa80-588f1a7b5537"

# orphan: name/first_name swapped, zero FK references
ORPHAN_ID = "b3f19e0b-aed6-40ff-81dd-9b97f48e521f"

# ─── FK tables with polymorphic (kind, id) pairs ────────────────────────────
# (table, kind_col, id_col, lieferant_kind_value, subunternehmer_kind_value)
_POLY_TABLES = [
    ("documents",                 "owner_kind",   "owner_id",              "supplier",      "contractor"),
    ("documents_email_matches",   "entity_type",  "entity_id",             "lieferant",     "subunternehmer"),
    ("mail_stage_items",          "entity_kind",  "prematch_entity_id",    "lieferant",     "subunternehmer"),
    ("entity_emails",             "owner_kind",   "owner_id",              "supplier",      "contractor"),
    ("entity_email_match_patterns","entity_kind", "entity_id",             "lieferant",     "subunternehmer"),
    ("banking_accounts",          "owner_kind",   "owner_id",              "supplier",      "contractor"),
    ("documents_invoices",        "sender_type",  "sender_reference_id",   "lieferant",     "subunternehmer"),
]

# Direct FK tables (no kind column, just contractor_id / UUID column)
_DIRECT_TABLES = [
    ("contractor_contacts",  "contractor_id"),
    ("documents_timesheets", "contractor_id"),
    ("documents_suscheine",  "contractor_id"),
]


def _col_exists(db, table: str, col: str) -> bool:
    row = db.execute(
        text(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema='public' AND table_name=:t AND column_name=:c"
        ),
        {"t": table, "c": col},
    ).fetchone()
    return row is not None


def _table_exists(db, table: str) -> bool:
    row = db.execute(
        text("SELECT 1 FROM information_schema.tables WHERE table_schema='public' AND table_name=:t"),
        {"t": table},
    ).fetchone()
    return row is not None


def _count(db, table: str, kind_col: str | None, id_col: str, kind_val: str | None, uuid: str) -> int:
    if not _table_exists(db, table):
        return 0
    if not _col_exists(db, table, id_col):
        return 0
    if kind_col and kind_val:
        if not _col_exists(db, table, kind_col):
            return 0
        return db.execute(
            text(f"SELECT COUNT(*) FROM {table} WHERE {id_col}::text=:uid AND {kind_col}=:kv"),
            {"uid": uuid, "kv": kind_val},
        ).scalar() or 0
    return db.execute(
        text(f"SELECT COUNT(*) FROM {table} WHERE {id_col}::text=:uid"),
        {"uid": uuid},
    ).scalar() or 0


def report(db) -> dict:
    """Build a full inventory report without any writes."""
    result: dict = {
        "canonical": CANONICAL_ID,
        "orphan": ORPHAN_ID,
        "orphan_to_canonical_repoints": {},
        "lieferant_residuals": {},
        "supplier_rows": 0,
    }

    # Check for any supplier rows by email
    result["supplier_rows"] = db.execute(
        text("SELECT COUNT(*) FROM suppliers WHERE deleted_at IS NULL AND lower(email)=lower(:e)"),
        {"e": GORECKI_EMAIL},
    ).scalar() or 0

    # Orphan → canonical repoints needed
    for table, kind_col, id_col, _, sub_kind in _POLY_TABLES:
        n = _count(db, table, None, id_col, None, ORPHAN_ID)
        if n:
            result["orphan_to_canonical_repoints"][f"{table}.{id_col}"] = n

    for table, id_col in _DIRECT_TABLES:
        n = _count(db, table, None, id_col, None, ORPHAN_ID)
        if n:
            result["orphan_to_canonical_repoints"][f"{table}.{id_col}"] = n

    # Residual lieferant/supplier references by canonical_id
    for table, kind_col, id_col, lief_kind, _ in _POLY_TABLES:
        n = _count(db, table, kind_col, id_col, lief_kind, CANONICAL_ID)
        if n:
            result["lieferant_residuals"][f"{table}.{id_col}({kind_col}={lief_kind})"] = n

    # Also check orphan for lieferant refs
    for table, kind_col, id_col, lief_kind, _ in _POLY_TABLES:
        n = _count(db, table, kind_col, id_col, lief_kind, ORPHAN_ID)
        if n:
            key = f"{table}.{id_col}({kind_col}={lief_kind}) [orphan]"
            result["lieferant_residuals"][key] = n

    return result


def apply_migration(db) -> dict:
    """Execute all repoints and soft-delete. Returns summary of rows changed."""
    summary: dict = {"repoints": {}, "lieferant_fixed": {}, "supplier_deleted": 0, "orphan_deleted": False}

    # 1. Repoint orphan → canonical in poly tables
    for table, kind_col, id_col, _, sub_kind in _POLY_TABLES:
        if not _table_exists(db, table) or not _col_exists(db, table, id_col):
            continue
        res = db.execute(
            text(f"UPDATE {table} SET {id_col}=:cid WHERE {id_col}::text=:oid"),
            {"cid": CANONICAL_ID, "oid": ORPHAN_ID},
        )
        if res.rowcount:
            summary["repoints"][f"{table}.{id_col}"] = res.rowcount

    # 2. Repoint orphan in direct FK tables
    for table, id_col in _DIRECT_TABLES:
        if not _table_exists(db, table) or not _col_exists(db, table, id_col):
            continue
        res = db.execute(
            text(f"UPDATE {table} SET {id_col}=:cid WHERE {id_col}::text=:oid"),
            {"cid": CANONICAL_ID, "oid": ORPHAN_ID},
        )
        if res.rowcount:
            summary["repoints"][f"{table}.{id_col}"] = res.rowcount

    # 3. Fix residual lieferant/supplier entity_kind references for canonical id
    for table, kind_col, id_col, lief_kind, sub_kind in _POLY_TABLES:
        if not _table_exists(db, table):
            continue
        if not _col_exists(db, table, id_col) or not _col_exists(db, table, kind_col):
            continue
        res = db.execute(
            text(
                f"UPDATE {table} SET {kind_col}=:sk "
                f"WHERE {id_col}::text=:cid AND {kind_col}=:lk"
            ),
            {"sk": sub_kind, "cid": CANONICAL_ID, "lk": lief_kind},
        )
        if res.rowcount:
            summary["lieferant_fixed"][f"{table}.{kind_col}"] = res.rowcount
        # Same for orphan id (before repoint, some may remain)
        res2 = db.execute(
            text(
                f"UPDATE {table} SET {kind_col}=:sk "
                f"WHERE {id_col}::text=:oid AND {kind_col}=:lk"
            ),
            {"sk": sub_kind, "oid": ORPHAN_ID, "lk": lief_kind},
        )
        if res2.rowcount:
            summary["lieferant_fixed"][f"{table}.{kind_col}[orphan]"] = res2.rowcount

    # 4. Soft-delete orphan contractor
    res = db.execute(
        text("UPDATE contractors SET deleted_at=now() WHERE id=:oid AND deleted_at IS NULL"),
        {"oid": ORPHAN_ID},
    )
    summary["orphan_deleted"] = res.rowcount > 0

    # 5. Soft-delete any supplier rows by email
    res = db.execute(
        text(
            "UPDATE suppliers SET deleted_at=now() "
            "WHERE deleted_at IS NULL AND lower(email)=lower(:e)"
        ),
        {"e": GORECKI_EMAIL},
    )
    summary["supplier_deleted"] = res.rowcount

    return summary


def main() -> None:
    apply = "--apply" in sys.argv

    with SessionLocal() as db:
        rpt = report(db)
        print("\n=== Gorecki Migration Report ===")
        print(f"Canonical contractor: {rpt['canonical']}")
        print(f"Orphan   contractor: {rpt['orphan']}")
        print(f"Supplier rows (by email): {rpt['supplier_rows']}")
        if rpt["orphan_to_canonical_repoints"]:
            print("\nOrphan → canonical repoints needed:")
            for k, v in rpt["orphan_to_canonical_repoints"].items():
                print(f"  {k}: {v} row(s)")
        else:
            print("\nNo orphan repoints needed (orphan has zero FK references).")
        if rpt["lieferant_residuals"]:
            print("\nResidual lieferant/supplier kind values to fix:")
            for k, v in rpt["lieferant_residuals"].items():
                print(f"  {k}: {v} row(s)")
        else:
            print("No residual lieferant kind values found.")

        if not apply:
            print("\n[DRY-RUN] No writes made. Re-run with --apply to execute.")
            return

        print("\n[APPLY] Executing migration...")
        summary = apply_migration(db)
        db.commit()
        print("Repoints applied:", summary["repoints"] or "none")
        print("Lieferant kind fixed:", summary["lieferant_fixed"] or "none")
        print(f"Orphan soft-deleted: {summary['orphan_deleted']}")
        print(f"Supplier rows deleted: {summary['supplier_deleted']}")
        print("\n[APPLY] Done. Migration complete.")


if __name__ == "__main__":
    main()
