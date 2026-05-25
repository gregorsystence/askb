"""Create or update matching-only other_contact from classification workspace."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.forms.types import CommitStep, FormContext, FormField, FormModule, FormValidation, SubmitPlan

FORM_CODE = "other_contact_data"

FIELD_ORDER = [
    "email",
    "firma",
    "contact_firstname",
    "contact_lastname",
    "notes",
]

LABELS = {
    "email": "E-Mail",
    "firma": "Firma",
    "contact_firstname": "Vorname",
    "contact_lastname": "Nachname",
    "notes": "Notiz",
}

REQUIRED = {"email"}

FIELDS = [
    FormField(key=k, label_de=LABELS[k], type="text", required=k in REQUIRED)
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
        steps=[
            CommitStep(
                handler="other_contact_upsert",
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
