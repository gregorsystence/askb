"""Bank account enrichment form."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.forms.types import CommitStep, FormContext, FormField, FormModule, FormValidation, SubmitPlan

FORM_CODE = "add_account_data"

FIELD_ORDER = ["owner_kind", "owner_id", "bankname", "blz", "iban", "bic", "account_holder_name"]

LABELS = {
    "owner_kind": "Entitätstyp",
    "owner_id": "Entitäts-ID",
    "bankname": "Bankname",
    "blz": "BLZ",
    "iban": "IBAN",
    "bic": "BIC",
    "account_holder_name": "Kontoinhaber",
}

REQUIRED = {"iban", "owner_kind", "owner_id"}

FIELDS = [
    FormField(key=k, label_de=LABELS[k], type="text", required=k in REQUIRED, db_table="banking_accounts", db_column=k)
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
        steps=[CommitStep(handler="banking_account_upsert", payload={"fields": payload, "scope": context.scope})],
    )


MODULE = FormModule(form_code=FORM_CODE, fields=FIELDS, validate=validate, build_prefill=build_prefill, build_submit_plan=build_submit_plan)
