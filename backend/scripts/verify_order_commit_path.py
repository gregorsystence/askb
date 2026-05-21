#!/usr/bin/env python3
"""Verify order commit/storage prerequisites."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select, text

from app.core.db import SessionLocal
from app.models.document_order import DocumentOrder


def main() -> int:
    with SessionLocal() as db:
        storage = db.execute(
            text(
                "SELECT storage_data_table FROM document_types WHERE code='purchase_order' AND deleted_at IS NULL"
            )
        ).scalar_one_or_none()
        order_count = db.execute(
            select(DocumentOrder).where(DocumentOrder.deleted_at.is_(None))
        ).scalars().all()
    print({"purchase_order_storage_table": storage, "documents_orders_count": len(order_count)})
    if storage != "documents_orders":
        print("FAIL: purchase_order storage_data_table must be documents_orders")
        return 1
    print("verify_order_commit_path: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
