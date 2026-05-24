#!/usr/bin/env python3
"""Audit Alembic buzzword seeds against heuristic_migration_inventory (HM-10)."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document_value_buzzword import DocumentValueBuzzword

INVENTORY = REPO / "docs/heuristic_migration_inventory.md"
MIGRATION_GLOBS = [
    "0061*.py",
    "0074*.py",
    "0075*.py",
    "0076*.py",
    "0077*.py",
    "0078*.py",
    "0079*.py",
]


def _inventory_field_keys() -> set[str]:
    if not INVENTORY.is_file():
        return set()
    text = INVENTORY.read_text(encoding="utf-8")
    return set(re.findall(r"`doc_type_([a-z0-9_]+)`", text))


def main() -> int:
    violations: list[str] = []
    if not INVENTORY.is_file():
        violations.append("missing:heuristic_migration_inventory.md")

    db = SessionLocal()
    try:
        rows = db.execute(
            select(DocumentValueBuzzword.field_key, DocumentValueBuzzword.pattern).where(
                DocumentValueBuzzword.deleted_at.is_(None),
                DocumentValueBuzzword.is_active.is_(True),
            )
        ).all()
        db_pairs = {(str(fk).lower(), str(p).lower().strip()) for fk, p in rows}
    finally:
        db.close()

    versions_dir = ROOT / "alembic/versions"
    seed_patterns: set[tuple[str, str]] = set()
    for glob in MIGRATION_GLOBS:
        for path in versions_dir.glob(glob):
            content = path.read_text(encoding="utf-8")
            for fk, pat in re.findall(
                r"field_key['\"]?\s*[:=]\s*['\"](doc_type_[^'\"]+)['\"].*?pattern['\"]?\s*[:=]\s*['\"]([^'\"]+)['\"]",
                content,
                re.DOTALL,
            ):
                seed_patterns.add((fk.lower(), pat.lower().strip()))

    duplicate_in_db = []
    seen: set[tuple[str, str]] = set()
    for pair in db_pairs:
        if pair in seen:
            duplicate_in_db.append(pair)
        seen.add(pair)

    if duplicate_in_db:
        violations.append(f"duplicate_db_buzzwords:{len(duplicate_in_db)}")

    inv_keys = _inventory_field_keys()
    missing_in_db = [k for k in sorted(inv_keys) if not any(fk.endswith(k) for fk, _ in db_pairs)]
    if missing_in_db and len(db_pairs) == 0:
        violations.append("db_buzzwords_empty_run_migrate_scripts")

    out = {
        "ok": not violations,
        "violations": violations,
        "db_buzzword_count": len(db_pairs),
        "seed_migration_files": len(list(versions_dir.glob("007*.py"))),
        "inventory_doc_type_keys": len(inv_keys),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 2 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
