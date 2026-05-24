"""Create entity + optional contact from unknown mail sender."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.forms.types import CommitStep, FormContext, FormField, FormModule, FormValidation, SubmitPlan

FORM_CODE = "add_entity_from_mail"

FIELD_ORDER = [
    "entity_kind",
    "company_name",
    "contact_firstname",
    "contact_lastname",
    "email",
    "phone",
    "street",
    "postal_code",
    "city",
]

LABELS = {
    "entity_kind": "Entitätstyp",
    "company_name": "Firma",
    "contact_firstname": "Vorname",
    "contact_lastname": "Nachname",
    "email": "E-Mail",
    "phone": "Telefon",
    "street": "Strasse",
    "postal_code": "PLZ",
    "city": "Ort",
}

REQUIRED = {"entity_kind", "email"}

FIELDS = [
    FormField(key=k, label_de=LABELS[k], type="text", required=k in REQUIRED)
    for k in FIELD_ORDER
]


def validate(payload: dict[str, Any], context: FormContext) -> FormValidation:
    del context
    errors = {k: "Pflichtfeld" for k in REQUIRED if not str(payload.get(k) or "").strip()}
    kind = str(payload.get("entity_kind") or "").strip()
    if kind and kind not in {"kunde", "lieferant", "subunternehmer", "other"}:
        errors["entity_kind"] = "Ungültiger Entitätstyp"
    return FormValidation(valid=not errors, errors=errors)


def build_prefill(db: Session, context: FormContext) -> dict[str, Any]:
    del db
    return dict(context.extra.get("prefill") or {})


def build_submit_plan(payload: dict[str, Any], context: FormContext) -> SubmitPlan:
    return SubmitPlan(
        form_code=FORM_CODE,
        steps=[
            CommitStep(
                handler="entity_from_mail_upsert",
                payload={"fields": payload, "scope": context.scope},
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
