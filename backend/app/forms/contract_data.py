"""Contract form — single source of truth for field keys (backend).

SU-Scheine principle: one form for all contract subtypes (werkvertrag / rahmenvertrag
/ nda / ...), discriminated by ``contract_subtype``. Invoice-derived value fields plus
the Auftraggeber/Auftragnehmer party blocks, signature status and the (read-only) full
text preview. Direct columns map to ``documents_contracts``; party blocks are UX/display
fields that ``commit_contract_document`` resolves to entity references.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.forms.types import CommitStep, FormContext, FormField, FormModule, FormValidation, SubmitPlan

FORM_CODE = "contract"

CONTRACT_SUBTYPE_CODES = [
    "contract",
    "werkvertrag",
    "rahmenvertrag",
    "nda",
    "contract_amendment",
    "equipmentliste",
    "ehs_terms",
    "agb_subcontractor",
    "workpackage",
]

LABELS: dict[str, str] = {
    "contract_subtype": "Vertragstyp",
    "contract_number": "Vertragsnummer",
    "project_number": "Projekt-/Bestell-Nr.",
    "contract_date": "Vertragsdatum",
    "contract_until": "Laufzeit bis",
    "contract_name": "Vertragsbezeichnung",
    "signature_status": "Signaturstatus",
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
    "document_text_german": "Volltext (DE)",
    "document_text_original": "Volltext (Original/PL)",
    "notes": "Notizen",
}

# Columns persisted directly on documents_contracts.
COLUMN_FIELDS: list[str] = [
    "contract_subtype",
    "contract_number",
    "project_number",
    "contract_date",
    "contract_until",
    "contract_name",
    "signature_status",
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
# Read-only full-text preview (DE + original/Polish).
TEXT_FIELDS: list[str] = ["document_text_german", "document_text_original"]

FIELD_ORDER: list[str] = [*COLUMN_FIELDS, *PARTY_FIELDS, *TEXT_FIELDS, "notes"]

MONEY_FIELDS = {"value_net_euro", "value_vat_euro", "value_gross_euro"}
PERCENT_FIELDS = {"value_vat_percent"}
DATE_FIELDS = {"contract_date", "contract_until"}
SELECT_FIELDS = {"contract_subtype", "signature_status"}
READONLY_FIELDS = set(TEXT_FIELDS)


def _field_type(key: str) -> str:
    if key in MONEY_FIELDS:
        return "money"
    if key in PERCENT_FIELDS:
        return "percent"
    if key in DATE_FIELDS:
        return "date"
    if key in SELECT_FIELDS:
        return "select"
    if key in READONLY_FIELDS:
        return "readonly"
    return "text"


def _db_column(key: str) -> str | None:
    return key if key in COLUMN_FIELDS else None


FIELDS: list[FormField] = [
    FormField(
        key=key,
        label_de=LABELS.get(key, key),
        type=_field_type(key),  # type: ignore[arg-type]
        required=key == "contract_subtype",
        db_table="documents_contracts" if key in COLUMN_FIELDS else None,
        db_column=_db_column(key),
    )
    for key in FIELD_ORDER
]


def validate(payload: dict[str, Any], context: FormContext) -> FormValidation:
    del context
    errors: dict[str, str] = {}
    for fld in FIELDS:
        if not fld.required:
            continue
        val = payload.get(fld.key)
        if val is None or (isinstance(val, str) and not val.strip()):
            errors[fld.key] = "Pflichtfeld"
    # A contract needs an identifier: contract_number OR project_number.
    if not str(payload.get("contract_number") or "").strip() and not str(payload.get("project_number") or "").strip():
        errors["contract_number"] = "Vertrags- oder Projektnummer erforderlich"
    return FormValidation(valid=not errors, errors=errors)


def build_prefill(db: Session, context: FormContext) -> dict[str, Any]:
    del db
    return dict(context.extra.get("prefill") or {})


def build_submit_plan(payload: dict[str, Any], context: FormContext) -> SubmitPlan:
    return SubmitPlan(
        form_code=FORM_CODE,
        steps=[
            CommitStep(
                handler="commit_contract_document",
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
