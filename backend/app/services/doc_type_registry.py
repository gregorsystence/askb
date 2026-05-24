"""Canonical document-type registry for mail + SharePoint classification."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document import DocumentType
from app.services.text_extraction import ALLOWED_DOC_TYPE_CODES, TYPE_HINTS

STORAGE_SUSCHEINE = "documents_suscheine"
STORAGE_OTHER = "documents_other"
LEGACY_STORAGE_DOCUMENTS = "documents"


def normalize_storage_table(value: str | None) -> str:
    raw = str(value or "").strip().lower()
    if raw in {"", LEGACY_STORAGE_DOCUMENTS}:
        return STORAGE_SUSCHEINE
    return raw or STORAGE_SUSCHEINE


def is_suscheine_storage_table(value: str | None) -> bool:
    return normalize_storage_table(value) == STORAGE_SUSCHEINE


def is_other_storage_table(value: str | None) -> bool:
    return normalize_storage_table(value) == STORAGE_OTHER

# DB / heuristic codes -> matcher route codes (subscheine_bool, route.py).
DOC_TYPE_TO_MATCHER: dict[str, str] = {
    "a1": "a1_certificate",
    "forklift_license": "stapler_certificate",
    "lift_platform_license": "lift_certificate",
    "welder_pass": "welder_certificate",
    "insurance": "insurance_certificate",
    "tax_certificate": "tax_certificate",
    "first_aid_certificate": "first_aid_certificate",
    "other_proof": "subschein",
}

# Matcher / legacy aliases -> canonical DB codes.
DOC_TYPE_ALIASES: dict[str, str] = {
    "a1_certificate": "a1",
    "stapler_certificate": "forklift_license",
    "lift_certificate": "lift_platform_license",
    "welder_certificate": "welder_pass",
    "insurance_certificate": "insurance",
    "subschein": "other_proof",
    "certificate": "other_proof",
    "pass": "other_proof",
    "nachweis": "other_proof",
    "rechnung": "supplier_invoice",
    "invoice": "supplier_invoice",
    "faktura": "supplier_invoice",
}

_SUBSCHEINE_DB_CODES = frozenset(
    {
        "a1",
        "first_aid_certificate",
        "insurance",
        "forklift_license",
        "lift_platform_license",
        "welder_pass",
        "tax_certificate",
        "other_proof",
    }
)

_SUBSCHEINE_MATCHER_CODES = frozenset(
    {
        "a1_certificate",
        "stapler_certificate",
        "lift_certificate",
        "welder_certificate",
        "insurance_certificate",
        "tax_certificate",
        "subschein",
        "certificate",
        "pass",
        "nachweis",
    }
)


def normalize_doc_type_code(code: str | None) -> str:
    value = str(code or "").strip().lower()
    if not value:
        return ""
    return DOC_TYPE_ALIASES.get(value, value)


def resolve_matcher_code(code: str | None) -> str:
    canonical = normalize_doc_type_code(code)
    if not canonical:
        return ""
    return DOC_TYPE_TO_MATCHER.get(canonical, canonical)


def is_subscheine_code(code: str | None) -> bool:
    canonical = normalize_doc_type_code(code)
    matcher = resolve_matcher_code(canonical)
    return canonical in _SUBSCHEINE_DB_CODES or matcher in _SUBSCHEINE_MATCHER_CODES


def keyword_hints() -> list[tuple[str, tuple[str, ...]]]:
    return list(TYPE_HINTS)


def allowed_doc_type_codes() -> tuple[str, ...]:
    return ALLOWED_DOC_TYPE_CODES


def resolve_storage_data_table(db: Session, code: str) -> str:
    canonical = normalize_doc_type_code(code)
    if not canonical:
        return STORAGE_SUSCHEINE
    row = db.execute(
        select(DocumentType.storage_data_table, DocumentType.storage_target_table)
        .where(DocumentType.code == canonical)
        .order_by(DocumentType.created_at.desc())
        .limit(1)
    ).one_or_none()
    if row is None:
        return STORAGE_SUSCHEINE
    storage_data_table, storage_target_table = row
    value = str(storage_data_table or storage_target_table or "").strip().lower()
    return normalize_storage_table(value)


__all__ = [
    "DOC_TYPE_ALIASES",
    "DOC_TYPE_TO_MATCHER",
    "LEGACY_STORAGE_DOCUMENTS",
    "STORAGE_OTHER",
    "STORAGE_SUSCHEINE",
    "allowed_doc_type_codes",
    "is_other_storage_table",
    "is_subscheine_code",
    "is_suscheine_storage_table",
    "keyword_hints",
    "normalize_doc_type_code",
    "normalize_storage_table",
    "resolve_matcher_code",
    "resolve_storage_data_table",
]
