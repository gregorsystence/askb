"""Document integrity package — archive duplicate/version checks (stage-independent)."""
from app.services.document_integrity.orchestrator import (
    classify_commit_integrity,
    evaluate_file_integrity,
    sha256_bytes,
)
from app.services.document_integrity.types import FindingKind, IntegrityClass, ScanMode, ScanRunStatus

__all__ = [
    "FindingKind",
    "IntegrityClass",
    "ScanMode",
    "ScanRunStatus",
    "classify_commit_integrity",
    "evaluate_file_integrity",
    "sha256_bytes",
]
