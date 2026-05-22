"""Doc-type module registry for reclassification."""
from __future__ import annotations

from typing import Any

from app.tools.reclassify.doc_types import generic, invoice, subscheine


_REGISTRY: dict[str, Any] = {}


def _ensure_registry() -> dict[str, Any]:
    if _REGISTRY:
        return _REGISTRY
    for mod in (invoice, subscheine, generic):
        for code in mod.DOC_TYPE_CODES:
            _REGISTRY[code] = mod
    return _REGISTRY


def get_doc_type_module(code: str) -> Any:
    normalized = str(code or "").strip().lower()
    registry = _ensure_registry()
    if normalized in registry:
        return registry[normalized]
    return generic


def field_schema_for_code(code: str) -> list[dict[str, Any]]:
    mod = get_doc_type_module(code)
    if hasattr(mod, "field_schema_for_doc_type"):
        return list(mod.field_schema_for_doc_type(code))
    return list(mod.FIELD_SCHEMA)


def merge_accepted_with_user_fields(decision_fields: dict[str, Any], user_fields: dict[str, Any] | None) -> dict[str, Any]:
    merged = dict(decision_fields or {})
    for key, value in (user_fields or {}).items():
        if value is not None and str(value).strip() != "":
            merged[key] = value
    return merged
