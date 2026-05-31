"""Purchase order form — single source of truth for field keys (backend).

Invoice-derived but standalone: project/order/contract numbers, amounts, and the
Auftraggeber/Auftragnehmer party blocks plus a dynamic position list (``lines``).
Direct columns map to ``documents_orders``; party blocks are UX/display fields
that ``commit_order_document`` resolves to entity references.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.forms.types import CommitStep, FormContext, FormField, FormModule, FormValidation, SubmitPlan

FORM_CODE = "order_incoming"

LABELS: dict[str, str] = {
    "order_number": "Bestellnummer",
    "project_number": "Projektnummer",
    "contract_number": "Vertragsnummer",
    "order_date": "Bestelldatum",
    "direction": "Richtung",
    "service_period_start": "Leistungszeitraum von",
    "service_period_end": "Leistungszeitraum bis",
    "value_net_euro": "Netto EUR",
    "value_vat_percent": "USt %",
    "value_vat_euro": "USt EUR",
    "value_gross_euro": "Brutto EUR",
    "auftraggeber_company": "Auftraggeber Firma",
    "auftraggeber_street": "Auftraggeber Strasse",
    "auftraggeber_hausnr": "Auftraggeber Hausnr.",
    "auftraggeber_plz": "Auftraggeber PLZ",
    "auftraggeber_city": "Auftraggeber Ort",
    "auftraggeber_country": "Auftraggeber Land",
    "auftragnehmer_company": "Auftragnehmer Firma",
    "auftragnehmer_street": "Auftragnehmer Strasse",
    "auftragnehmer_hausnr": "Auftragnehmer Hausnr.",
    "auftragnehmer_plz": "Auftragnehmer PLZ",
    "auftragnehmer_city": "Auftragnehmer Ort",
    "auftragnehmer_country": "Auftragnehmer Land",
    "notes": "Notizen",
    "lines": "Positionen",
}

# Columns persisted directly on documents_orders.
COLUMN_FIELDS: list[str] = [
    "order_number",
    "project_number",
    "contract_number",
    "order_date",
    "direction",
    "service_period_start",
    "service_period_end",
    "value_net_euro",
    "value_vat_percent",
    "value_vat_euro",
    "value_gross_euro",
]
# Party display blocks (resolved to entity refs at commit, not direct columns).
PARTY_FIELDS: list[str] = [
    "auftraggeber_company",
    "auftraggeber_street",
    "auftraggeber_hausnr",
    "auftraggeber_plz",
    "auftraggeber_city",
    "auftraggeber_country",
    "auftragnehmer_company",
    "auftragnehmer_street",
    "auftragnehmer_hausnr",
    "auftragnehmer_plz",
    "auftragnehmer_city",
    "auftragnehmer_country",
]

FIELD_ORDER: list[str] = [*COLUMN_FIELDS, *PARTY_FIELDS, "notes", "lines"]

MONEY_FIELDS = {"value_net_euro", "value_vat_euro", "value_gross_euro"}
PERCENT_FIELDS = {"value_vat_percent"}
DATE_FIELDS = {"order_date", "service_period_start", "service_period_end"}


def _field_type(key: str) -> str:
    if key in MONEY_FIELDS:
        return "money"
    if key in PERCENT_FIELDS:
        return "percent"
    if key in DATE_FIELDS:
        return "date"
    if key == "direction":
        return "select"
    if key == "lines":
        return "lines"
    return "text"


def _db_column(key: str) -> str | None:
    return key if key in COLUMN_FIELDS else None


FIELDS: list[FormField] = [
    FormField(
        key=key,
        label_de=LABELS.get(key, key),
        type=_field_type(key),  # type: ignore[arg-type]
        required=key == "order_number",
        db_table="documents_orders" if key in COLUMN_FIELDS else None,
        db_column=_db_column(key),
    )
    for key in FIELD_ORDER
]


def validate(payload: dict[str, Any], context: FormContext) -> FormValidation:
    errors: dict[str, str] = {}
    for fld in FIELDS:
        if not fld.required:
            continue
        val = payload.get(fld.key)
        if val is None or (isinstance(val, str) and not val.strip()):
            errors[fld.key] = "Pflichtfeld"
    return FormValidation(valid=not errors, errors=errors)


def build_prefill(db: Session, context: FormContext) -> dict[str, Any]:
    del db
    return dict(context.extra.get("prefill") or {})


def build_submit_plan(payload: dict[str, Any], context: FormContext) -> SubmitPlan:
    return SubmitPlan(
        form_code=FORM_CODE,
        steps=[
            CommitStep(
                handler="commit_order_document",
                payload={
                    "user_fields": payload,
                    "scope": context.scope,
                    "target_id": context.target_id,
                    "attachment_id": context.attachment_id,
                    "doc_type_code": context.doc_type_code,
                },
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
