"""merge_contractor_ciesla.py

Führt die zwei Duplikat-Einträge für Robert Cieśla zusammen:

  Eintrag A (zu löschen):  8af9f40b-660b-4dbc-9d87-50d4acba686b  (Cieśla, minimal)
  Eintrag B (zu behalten): 1b264e16-3046-475e-9ff7-7423d269f2d7  (Ciesla + Firmenname)

Alle verknüpften Dokumente/Einträge werden von A → B migriert.
Danach: Akzent in Eintrag B wiederherstellen, Eintrag A soft-löschen.

--apply nötig für Persistierung. Ohne --apply ist es ein Dry-Run.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text

from app.core.db import SessionLocal

ID_A = "8af9f40b-660b-4dbc-9d87-50d4acba686b"  # zu löschen (minimal)
ID_B = "1b264e16-3046-475e-9ff7-7423d269f2d7"  # zu behalten (vollständig)

# (Tabellenname, Spaltenname, optionaler WHERE-Zusatz)
CONTRACTOR_ID_TABLES = [
    ("billing_run_results",             "contractor_id",      ""),
    ("contractor_contacts",             "contractor_id",      ""),
    ("contractor_document_requirements","contractor_id",      ""),
    ("customer_timesheet_entries",      "contractor_id",      ""),
    ("subcontractor_invoice_entries",   "contractor_id",      ""),
]

SENDER_REF_TABLES = [
    ("documents_invoices",       "sender_reference_id", "AND sender_type = 'subunternehmer'"),
    ("documents_invoices_wrong", "sender_reference_id", "AND sender_type = 'subunternehmer'"),
    ("documents_contracts",      "sender_reference_id", "AND sender_type = 'subunternehmer'"),
    ("documents_timesheets",     "sender_reference_id", "AND sender_type = 'subunternehmer'"),
    ("documents_orders",         "sender_reference_id", "AND sender_type = 'subunternehmer'"),
    ("invoice_learning_memory",  "sender_reference_id", ""),
]

OWNER_ID_TABLES = [
    ("documents_suscheine", "owner_id", "AND owner_kind = 'contractor'"),
]

STAGE_ITEM_TABLES = [
    ("mail_stage_items", "prematch_entity_id", "AND entity_kind = 'subunternehmer'"),
]


def count_rows(db, table: str, col: str, val: str, extra: str = "") -> int:
    result = db.execute(
        text(f"SELECT COUNT(*) FROM {table} WHERE {col} = '{val}' {extra}")
    ).scalar()
    return int(result or 0)


def migrate_table(db, table: str, col: str, from_id: str, to_id: str, extra: str, apply: bool) -> int:
    n = count_rows(db, table, col, from_id, extra)
    if n == 0:
        return 0
    print(f"  [{table}.{col}] {n} Zeilen migrieren A→B{' (extra: ' + extra.strip() + ')' if extra.strip() else ''}")
    if apply:
        db.execute(
            text(f"UPDATE {table} SET {col} = '{to_id}' WHERE {col} = '{from_id}' {extra}")
        )
    return n


def run(apply: bool) -> None:
    with SessionLocal() as db:
        # Aktuellen Zustand prüfen
        a = db.execute(
            text("SELECT contractor_name, contractor_first_name, contractor_company, deleted_at FROM contractors WHERE id = :id"),
            {"id": ID_A},
        ).fetchone()
        b = db.execute(
            text("SELECT contractor_name, contractor_first_name, contractor_company, deleted_at FROM contractors WHERE id = :id"),
            {"id": ID_B},
        ).fetchone()

        if a is None:
            print(f"FEHLER: Eintrag A ({ID_A}) nicht gefunden.")
            return
        if b is None:
            print(f"FEHLER: Eintrag B ({ID_B}) nicht gefunden.")
            return

        print(f"Eintrag A (wird gelöscht): {a.contractor_first_name} {a.contractor_name} | company={a.contractor_company} | deleted_at={a.deleted_at}")
        print(f"Eintrag B (bleibt):        {b.contractor_first_name} {b.contractor_name} | company={b.contractor_company} | deleted_at={b.deleted_at}")

        if a.deleted_at is not None:
            print("Eintrag A ist bereits gelöscht — Script ist idempotent, nichts zu tun.")
            return

        total = 0
        print("\n--- Verknüpfte Zeilen migrieren ---")

        for table, col, extra in CONTRACTOR_ID_TABLES:
            total += migrate_table(db, table, col, ID_A, ID_B, extra, apply)

        for table, col, extra in SENDER_REF_TABLES:
            total += migrate_table(db, table, col, ID_A, ID_B, extra, apply)

        for table, col, extra in OWNER_ID_TABLES:
            total += migrate_table(db, table, col, ID_A, ID_B, extra, apply)

        for table, col, extra in STAGE_ITEM_TABLES:
            total += migrate_table(db, table, col, ID_A, ID_B, extra, apply)

        print(f"\nGesamt migriert: {total} Zeilen")

        print(f"\n--- Eintrag B: Akzent wiederherstellen (Cieśla) ---")
        if apply:
            db.execute(
                text("UPDATE contractors SET contractor_name = 'Cieśla', updated_at = now() WHERE id = :id"),
                {"id": ID_B},
            )
            print("  contractor_name = 'Cieśla' gesetzt")

        print(f"\n--- Eintrag A soft-löschen ---")
        if apply:
            db.execute(
                text("UPDATE contractors SET deleted_at = now(), updated_at = now() WHERE id = :id"),
                {"id": ID_A},
            )
            print(f"  Eintrag A ({ID_A}) als gelöscht markiert")

        if apply:
            db.commit()
            print("\n[APPLIED] Alle Änderungen persistiert.")
        else:
            print("\n[DRY-RUN] --apply fehlt → keine Änderungen persistiert.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Robert Cieśla Duplikat-Merge")
    parser.add_argument("--apply", action="store_true", help="Änderungen persistieren")
    args = parser.parse_args()
    run(apply=args.apply)
