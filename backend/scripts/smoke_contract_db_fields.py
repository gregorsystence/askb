#!/usr/bin/env python3
"""Smoke: documents_contracts carries every new contract column + self-FK +
the unlimited full-text columns (DE + original/PL) + contract value fields.

Also asserts the storage routing for purchase_order / contract is unchanged.
Run from backend/: .venv/bin/python scripts/smoke_contract_db_fields.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import inspect, text

from app.core.db import SessionLocal, engine

_REQUIRED_COLUMNS = {
    "contract_subtype",
    "project_number",
    "signature_status",
    "signature_source",
    "party_bucket",
    "value_net_euro",
    "value_vat_percent",
    "value_vat_euro",
    "value_gross_euro",
    "parent_contract_id",
    "superseded_by_id",
    "is_superseded",
    "superseded_at",
    # Full text (unlimited TEXT): original = source/PL, german = DE translation.
    "document_text_original",
    "document_text_german",
}


def main() -> int:
    insp = inspect(engine)
    cols = {c["name"]: c for c in insp.get_columns("documents_contracts")}
    missing = sorted(_REQUIRED_COLUMNS - set(cols))
    if missing:
        print(f"FAIL missing columns: {missing}")
        return 1

    # Full-text columns must be unlimited TEXT (no length cap).
    for tcol in ("document_text_original", "document_text_german"):
        col_type = str(cols[tcol]["type"]).upper()
        if "TEXT" not in col_type:
            print(f"FAIL {tcol} is {col_type}, expected TEXT")
            return 1

    # Self-referential foreign keys for hierarchy + supersede.
    fks = insp.get_foreign_keys("documents_contracts")
    self_fk_cols = {
        col
        for fk in fks
        if fk.get("referred_table") == "documents_contracts"
        for col in fk.get("constrained_columns", [])
    }
    for needed in ("parent_contract_id", "superseded_by_id"):
        if needed not in self_fk_cols:
            print(f"FAIL {needed} is not a self-FK to documents_contracts")
            return 1

    # Storage routing unchanged: purchase_order -> documents_orders, contract -> documents_contracts.
    with SessionLocal() as db:
        rows = dict(
            db.execute(
                text(
                    "SELECT code, storage_data_table FROM document_types "
                    "WHERE code IN ('purchase_order','contract','werkvertrag','rahmenvertrag','nda',"
                    "'contract_amendment','equipmentliste','ehs_terms','agb_subcontractor','workpackage')"
                )
            ).all()
        )
    if rows.get("purchase_order") != "documents_orders":
        print(f"FAIL purchase_order storage changed: {rows.get('purchase_order')}")
        return 1
    for code in (
        "contract",
        "werkvertrag",
        "rahmenvertrag",
        "nda",
        "contract_amendment",
        "equipmentliste",
        "ehs_terms",
        "agb_subcontractor",
        "workpackage",
    ):
        if rows.get(code) != "documents_contracts":
            print(f"FAIL {code} storage = {rows.get(code)}, expected documents_contracts")
            return 1

    print("smoke_contract_db_fields_ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
