#!/usr/bin/env python3
"""Smoke: document integrity module + API helpers."""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.db import SessionLocal
from app.services.document_integrity.orchestrator import evaluate_file_integrity, sha256_bytes
from app.services.document_integrity.types import IntegrityClass


def main() -> int:
    db = SessionLocal()
    try:
        payload = b"%PDF-1.4 smoke integrity test"
        digest = sha256_bytes(payload)
        result = evaluate_file_integrity(db, content_hash=digest)
        assert result.integrity_class in IntegrityClass
        assert result.content_hash == digest

        empty = evaluate_file_integrity(db, content_hash="")
        assert empty.integrity_class == IntegrityClass.unique

        print("SMOKE_DOCUMENT_INTEGRITY_OK")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
