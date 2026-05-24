#!/usr/bin/env python3
"""Inventory bool-module keywords and optionally mirror to document_value_buzzwords.

Sources: invoice_bool.py, subscheine_bool.py, timesheet_bool.py (HM-BOOL-01..03).

Run:
  cd backend && ./.venv/bin/python scripts/migrate_bool_module_keywords.py
  cd backend && ./.venv/bin/python scripts/migrate_bool_module_keywords.py --apply
"""
from __future__ import annotations

import argparse
import inspect
import sys
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document_value_buzzword import DocumentValueBuzzword
from app.services.matchers import invoice_bool, subscheine_bool, timesheet_bool

SOURCE = "legacy_bool_mirror"
PRIORITY = 120


def _tuple_labels(module: Any, names: tuple[str, ...]) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    for name in names:
        value = getattr(module, name, None)
        if isinstance(value, tuple):
            module_name = module.__name__.split(".")[-1]
            field_key = f"bool_{module_name}_{name.lower()}"
            for item in value:
                text = str(item).strip()
                if text:
                    rows.append((module_name, field_key, text))
        elif value is not None and hasattr(value, "pattern"):
            module_name = module.__name__.split(".")[-1]
            field_key = f"bool_{module_name}_{name.lower()}"
            rows.append((module_name, field_key, str(getattr(value, "pattern", value))))
    return rows


def _dict_aliases(module: Any, name: str) -> list[tuple[str, str, str]]:
    value = getattr(module, name, None)
    if not isinstance(value, dict):
        return []
    module_name = module.__name__.split(".")[-1]
    rows: list[tuple[str, str, str]] = []
    for field, aliases in value.items():
        if not isinstance(aliases, tuple):
            continue
        field_key = f"bool_{module_name}_{name.lower()}_{field}"
        for alias in aliases:
            text = str(alias).strip()
            if text:
                rows.append((module_name, field_key, text))
    return rows


def collect_bool_keyword_inventory() -> list[tuple[str, str, str, bool]]:
    """Return (module, field_key, pattern, is_regex) rows."""
    inventory: list[tuple[str, str, str, bool]] = []

    invoice_names = (
        "_INVOICE_NO_LABELS",
        "_CORRECTION_TERMS",
        "_INVOICE_DATE_LABELS",
        "_PL_INVOICE_TEXT_SIGNALS",
    )
    for module_name, field_key, pattern in _tuple_labels(invoice_bool, invoice_names):
        inventory.append((module_name, field_key, pattern, False))
    for pattern in getattr(invoice_bool, "_DEFAULT_INVOICE_NR_PATTERNS", ()) or ():
        inventory.append(("invoice_bool", "bool_invoice_bool_default_invoice_nr_patterns", str(pattern), True))

    subscheine_names = (
        "_CERT_TYPE_LABELS",
        "_ISSUE_DATE_LABELS",
        "_VALID_FROM_LABELS",
        "_VALID_UNTIL_LABELS",
        "_REF_NO_LABELS",
    )
    cert_labels = getattr(subscheine_bool, "_CERT_TYPE_LABELS", ())
    if isinstance(cert_labels, tuple):
        for _cert_type, terms in cert_labels:
            field_key = f"bool_subscheine_bool_cert_type_{str(_cert_type).lower()}"
            for term in terms:
                text = str(term).strip()
                if text:
                    inventory.append(("subscheine_bool", field_key, text, False))
    for module_name, field_key, pattern in _tuple_labels(
        subscheine_bool,
        ("_ISSUE_DATE_LABELS", "_VALID_FROM_LABELS", "_VALID_UNTIL_LABELS", "_REF_NO_LABELS"),
    ):
        inventory.append((module_name, field_key, pattern, False))

    timesheet_names = ("_TIMESHEET_TYPE_LABELS", "_PERIOD_LABELS", "_HOURS_LABELS")
    for module_name, field_key, pattern in _tuple_labels(timesheet_bool, timesheet_names):
        inventory.append((module_name, field_key, pattern, False))
    for module_name, field_key, pattern in _dict_aliases(timesheet_bool, "_HEADER_ALIASES"):
        inventory.append((module_name, field_key, pattern, False))

    # De-duplicate while preserving first occurrence.
    seen: set[tuple[str, str]] = set()
    unique: list[tuple[str, str, str, bool]] = []
    for module, field_key, pattern, is_regex in inventory:
        token = (field_key, pattern.lower())
        if token in seen:
            continue
        seen.add(token)
        unique.append((module, field_key, pattern, is_regex))
    return unique


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Insert missing buzzword rows")
    parser.add_argument("--json", action="store_true", help="Print inventory as JSON lines")
    args = parser.parse_args()

    inventory = collect_bool_keyword_inventory()
    by_module: dict[str, int] = {}
    for module, _field_key, _pattern, _is_regex in inventory:
        by_module[module] = by_module.get(module, 0) + 1

    print("bool module keyword inventory (HM-BOOL-01..03):")
    for module, count in sorted(by_module.items()):
        source_file = inspect.getfile({"invoice_bool": invoice_bool, "subscheine_bool": subscheine_bool, "timesheet_bool": timesheet_bool}[module])
        print(f"  {module}: {count} keywords ({source_file})")
    print(f"total unique keywords: {len(inventory)}")

    if args.json:
        import json

        for module, field_key, pattern, is_regex in inventory:
            print(json.dumps({"module": module, "field_key": field_key, "pattern": pattern, "is_regex": is_regex}, ensure_ascii=False))
        return 0

    db = SessionLocal()
    try:
        existing = {
            (row.field_key, row.pattern.lower().strip(), bool(row.is_regex))
            for row in db.execute(
                select(
                    DocumentValueBuzzword.field_key,
                    DocumentValueBuzzword.pattern,
                    DocumentValueBuzzword.is_regex,
                ).where(
                    DocumentValueBuzzword.deleted_at.is_(None),
                    DocumentValueBuzzword.is_active.is_(True),
                    DocumentValueBuzzword.field_key.like("bool_%"),
                )
            ).all()
        }

        planned = [
            (module, field_key, pattern, is_regex)
            for module, field_key, pattern, is_regex in inventory
            if (field_key, pattern.lower().strip(), is_regex) not in existing
        ]

        print(f"missing buzzword rows: {len(planned)}")
        for module, field_key, pattern, is_regex in planned[:20]:
            kind = "regex" if is_regex else "literal"
            preview = pattern if len(pattern) <= 50 else pattern[:47] + "..."
            print(f"  + [{module}] {field_key} ({kind}): {preview!r}")
        if len(planned) > 20:
            print(f"  ... and {len(planned) - 20} more")

        if not args.apply:
            print("dry-run only (pass --apply to insert)")
            return 0

        inserted = 0
        for _module, field_key, pattern, is_regex in planned:
            db.add(
                DocumentValueBuzzword(
                    id=uuid.uuid4(),
                    field_key=field_key,
                    locale=None,
                    pattern=pattern,
                    priority=PRIORITY,
                    is_regex=is_regex,
                    is_active=True,
                )
            )
            inserted += 1
        db.commit()
        print(f"inserted: {inserted}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
