"""Entity address enrichment form.

Standalone, modular Step-7 enrichment: fill a matched entity's missing address from the
document. Writes only the entity address columns via the `entity_address_upsert` handler.
Does NOT reuse the invoice form. Symmetric to add_account_data (bank enrichment).
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.forms.types import CommitStep, FormContext, FormField, FormModule, FormValidation, SubmitPlan

FORM_CODE = "add_address_data"

FIELD_ORDER = ["owner_kind", "owner_id", "street", "house_number", "postal_code", "city", "country"]

LABELS = {
    "owner_kind": "Entitätstyp",
    "owner_id": "Entitäts-ID",
    "street": "Straße",
    "house_number": "Hausnr.",
    "postal_code": "PLZ",
    "city": "Ort",
    "country": "Land",
}

REQUIRED = {"owner_kind", "owner_id", "street", "city"}

FIELDS = [
    FormField(key=k, label_de=LABELS[k], type="text", required=k in REQUIRED, db_table="entity_address", db_column=k)
    for k in FIELD_ORDER
]


def validate(payload: dict[str, Any], context: FormContext) -> FormValidation:
    del context
    errors = {k: "Pflichtfeld" for k in REQUIRED if not str(payload.get(k) or "").strip()}
    return FormValidation(valid=not errors, errors=errors)


def build_prefill(db: Session, context: FormContext) -> dict[str, Any]:
    del db
    return dict(context.extra.get("prefill") or {})


def build_submit_plan(payload: dict[str, Any], context: FormContext) -> SubmitPlan:
    return SubmitPlan(
        form_code=FORM_CODE,
        steps=[CommitStep(handler="entity_address_upsert", payload={"fields": payload, "scope": context.scope})],
    )


MODULE = FormModule(form_code=FORM_CODE, fields=FIELDS, validate=validate, build_prefill=build_prefill, build_submit_plan=build_submit_plan)
