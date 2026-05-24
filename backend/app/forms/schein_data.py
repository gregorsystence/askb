"""Subschein / certificate form module."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.forms.types import CommitStep, FormContext, FormField, FormModule, FormValidation, SubmitPlan

FORM_CODE = "subschein"

FIELD_ORDER = [
    "document_type_code",
    "document_number",
    "issuer_name",
    "issue_date",
    "valid_from",
    "valid_until",
    "notes",
    "entity_kind",
    "entity_id",
    "contact_id",
    "contact_type",
]

LABELS = {
    "document_type_code": "Dokumenttyp",
    "document_number": "Schein-Nr.",
    "issuer_name": "Aussteller",
    "issue_date": "Ausstellungsdatum",
    "valid_from": "Gültig ab",
    "valid_until": "Gültig bis",
    "notes": "Notizen",
    "entity_kind": "Entität",
    "entity_id": "Entitäts-ID",
    "contact_id": "Kontakt-ID",
    "contact_type": "Kontakttyp",
}

REQUIRED = {"document_number", "entity_id", "contact_id"}

FIELDS: list[FormField] = [
    FormField(
        key=key,
        label_de=LABELS[key],
        type="date" if "date" in key else "text",
        required=key in REQUIRED,
        db_table="documents",
        db_column=key if key not in {"entity_kind", "entity_id", "contact_id", "contact_type"} else None,
    )
    for key in FIELD_ORDER
]


def validate(payload: dict[str, Any], context: FormContext) -> FormValidation:
    del context
    errors: dict[str, str] = {}
    for key in REQUIRED:
        if not str(payload.get(key) or "").strip():
            errors[key] = "Pflichtfeld"
    return FormValidation(valid=not errors, errors=errors)


def build_prefill(db: Session, context: FormContext) -> dict[str, Any]:
    del db
    raw = dict(context.extra.get("prefill") or {})
    if raw.get("schein_number") and not raw.get("document_number"):
        raw["document_number"] = raw["schein_number"]
    if raw.get("expiry_date") and not raw.get("valid_until"):
        raw["valid_until"] = raw["expiry_date"]
    return raw


def build_submit_plan(payload: dict[str, Any], context: FormContext) -> SubmitPlan:
    return SubmitPlan(
        form_code=FORM_CODE,
        steps=[
            CommitStep(
                handler="commit_subscheine_document",
                payload={"user_fields": payload, "scope": context.scope, "target_id": context.target_id},
            )
        ],
    )


MODULE = FormModule(
    form_code=FORM_CODE,
    fields=FIELDS,
    validate=validate,
    build_prefill=build_prefill,
    build_submit_plan=build_submit_plan,
)
