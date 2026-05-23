#!/usr/bin/env python3
"""Audit document_types vs doc_type_* buzzwords in document_value_buzzwords.

Run:
  cd backend && ./.venv/bin/python scripts/audit_doc_type_buzzwords.py
  cd backend && ./.venv/bin/python scripts/audit_doc_type_buzzwords.py --apply-missing
"""
from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.models.document import DocumentType
from app.models.document_value_buzzword import DocumentValueBuzzword
from app.services.doc_type_registry import is_subscheine_code
from scripts.migrate_term_catalog_to_buzzwords import TERM_CATALOG, _field_key

# Schein-relevant document types that should have buzzword coverage.
_SCHEIN_PRIORITY_CODES = frozenset(
    {
        "a1",
        "first_aid_certificate",
        "trade_registration",
        "forklift_license",
        "lift_platform_license",
        "welder_pass",
        "insurance",
        "tax_certificate",
        "other_proof",
        "su_scheine",
        "subcontractor_timesheet",
        "customer_timesheet",
    }
)


def _buzzword_counts(db) -> dict[str, int]:
    rows = db.execute(
        select(DocumentValueBuzzword.field_key, func.count())
        .where(
            DocumentValueBuzzword.field_key.like("doc_type_%"),
            DocumentValueBuzzword.deleted_at.is_(None),
            DocumentValueBuzzword.is_active.is_(True),
        )
        .group_by(DocumentValueBuzzword.field_key)
    ).all()
    out: dict[str, int] = {}
    for field_key, count in rows:
        code = str(field_key).replace("doc_type_", "", 1)
        out[code] = int(count)
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply-missing", action="store_true", help="Insert missing TERM_CATALOG buzzwords")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        doc_types = db.execute(select(DocumentType.code, DocumentType.label_de).order_by(DocumentType.code)).all()
        counts = _buzzword_counts(db)
        catalog_codes = {code for code, _terms in TERM_CATALOG}

        print("=== document_types without buzzwords ===")
        missing_any: list[tuple[str, str]] = []
        for code, label in doc_types:
            code_s = str(getattr(code, "value", code))
            if code_s not in counts:
                missing_any.append((code_s, str(label)))
                marker = "SCHEIN" if code_s in _SCHEIN_PRIORITY_CODES or is_subscheine_code(code_s) else "other"
                print(f"  [{marker}] {code_s} | {label}")

        print("\n=== TERM_CATALOG codes not in document_types ===")
        db_codes = {str(getattr(code, "value", code)) for code, _label in doc_types}
        for code in sorted(catalog_codes - db_codes):
            print(f"  catalog-only: {code}")

        print("\n=== schein priority codes with low buzzword count (<3) ===")
        for code in sorted(_SCHEIN_PRIORITY_CODES):
            cnt = counts.get(code, 0)
            if cnt < 3:
                print(f"  {code}: {cnt} buzzwords")

        if not args.apply_missing:
            print("\ndry-run only (pass --apply-missing to seed from TERM_CATALOG via migrate script)")
            return 0

        existing = {
            (row.field_key, row.pattern.lower().strip())
            for row in db.execute(
                select(DocumentValueBuzzword.field_key, DocumentValueBuzzword.pattern).where(
                    DocumentValueBuzzword.deleted_at.is_(None),
                    DocumentValueBuzzword.is_active.is_(True),
                )
            ).all()
        }
        inserted = 0
        for code, terms in TERM_CATALOG:
            field_key = _field_key(code)
            for term in terms:
                pattern = str(term).strip()
                if not pattern:
                    continue
                token = (field_key, pattern.lower())
                if token in existing:
                    continue
                priority = 130 if code == "subcontractor_timesheet" and "stundennachweis" in pattern.lower() else 100
                db.add(
                    DocumentValueBuzzword(
                        id=uuid.uuid4(),
                        field_key=field_key,
                        locale=None,
                        pattern=pattern,
                        priority=priority,
                        is_regex=False,
                        is_active=True,
                    )
                )
                inserted += 1
        db.commit()
        print(f"\ninserted: {inserted}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
