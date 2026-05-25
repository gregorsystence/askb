#!/usr/bin/env python3
"""Smoke: list_suscheine q-filter must not crash on nullable haystack fields."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.api.routes.documents import list_suscheine
from app.core.db import SessionLocal


def main() -> int:
    db = SessionLocal()
    try:
        for needle in ("Kieronski", "Sierocki", "nyk"):
            rows = list_suscheine(q=needle, limit=1000, db=db, _=None)
            assert isinstance(rows, list)
            print(f"smoke_suscheine_list_search: q={needle!r} -> {len(rows)} rows")
        print("smoke_suscheine_list_search: OK")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
