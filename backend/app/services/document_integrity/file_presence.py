"""Local file presence checks for integrity results."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from app.models.document_invoice import DocumentInvoice
from app.services import document_file_resolver as file_resolver
from app.services.document_integrity.types import FilePresence, IntegrityMatch
from app.services.invoice_file_storage import file_hash


def resolve_match_file_presence(db: Session, match: IntegrityMatch) -> FilePresence:
    path_str = str(match.file_path or "").strip()
    if match.storage_table == "documents_invoices":
        row = db.get(DocumentInvoice, match.row_id)
        if row is not None:
            resolved = file_resolver.resolve_invoice_file(db, row)
            if resolved.path and resolved.exists:
                return FilePresence(path=str(resolved.path), exists=True)
    if path_str:
        path = Path(path_str)
        return FilePresence(path=path_str, exists=path.is_file())
    return FilePresence(path=None, exists=False)


def verify_file_hash(path: Path, expected_hash: str) -> FilePresence:
    if not path.is_file():
        return FilePresence(path=str(path), exists=False)
    actual = file_hash(path)
    expected = str(expected_hash or "").strip()
    return FilePresence(
        path=str(path),
        exists=True,
        hash_verified=actual == expected if expected else None,
        actual_hash=actual,
    )
