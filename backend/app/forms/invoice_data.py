"""Invoice incoming form — single source of truth for field keys (backend)."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.forms.types import CommitStep, FormContext, FormField, FormModule, FormValidation, SubmitPlan

FORM_CODE = "invoice_incoming"

LABELS: dict[str, str] = {
    "sender_type": "Absender-Typ",
    "sender_reference_id": "Absender-Referenz",
    "invoice_type": "Rechnungstyp",
    "paid_status": "Zahlstatus",
    "classification_status": "Klassifizierungsstatus",
    "invoice_nr": "Rechnungsnummer",
    "invoice_date": "Rechnungsdatum",
    "tax_id": "Steuernummer",
    "value_net_euro": "Netto EUR",
    "value_vat_euro": "USt EUR",
    "value_vat_percent": "USt %",
    "value_gross_euro": "Brutto EUR",
    "tax_exchange": "Steuerschuldnerschaft",
    "sender_name": "Absender Nachname",
    "sender_firstname": "Absender Vorname",
    "sender_company": "Absender Firma",
    "sender_street": "Absender Strasse",
    "sender_hausnr": "Absender Hausnr.",
    "sender_plz": "Absender PLZ",
    "sender_city": "Absender Ort",
    "sender_country": "Absender Land",
    "sender_email": "Absender E-Mail",
    "recipient_name": "Empfänger Nachname",
    "recipient_firstname": "Empfänger Vorname",
    "recipient_company": "Empfänger Firma",
    "recipient_street": "Empfänger Strasse",
    "recipient_hausnr": "Empfänger Hausnr.",
    "recipient_plz": "Empfänger PLZ",
    "recipient_city": "Empfänger Ort",
    "recipient_country": "Empfänger Land",
}

FIELD_ORDER: list[str] = [
    "invoice_nr",
    "invoice_date",
    "tax_id",
    "value_net_euro",
    "value_gross_euro",
    "value_vat_percent",
    "value_vat_euro",
    "tax_exchange",
    "sender_name",
    "sender_firstname",
    "sender_company",
    "sender_street",
    "sender_hausnr",
    "sender_plz",
    "sender_city",
    "sender_country",
    "sender_email",
    "recipient_name",
    "recipient_firstname",
    "recipient_company",
    "recipient_street",
    "recipient_hausnr",
    "recipient_plz",
    "recipient_city",
    "recipient_country",
    "sender_type",
    "sender_reference_id",
    "invoice_type",
    "paid_status",
    "classification_status",
]

MONEY_FIELDS = {"value_net_euro", "value_vat_euro", "value_gross_euro"}
PERCENT_FIELDS = {"value_vat_percent"}
BOOLEAN_FIELDS = {"tax_exchange"}


def _field_type(key: str) -> str:
    if key in MONEY_FIELDS:
        return "money"
    if key in PERCENT_FIELDS:
        return "percent"
    if key in BOOLEAN_FIELDS:
        return "boolean"
    if key == "invoice_date":
        return "date"
    return "text"


FIELDS: list[FormField] = [
    FormField(
        key=key,
        label_de=LABELS.get(key, key),
        type=_field_type(key),  # type: ignore[arg-type]
        required=key in {"invoice_nr", "invoice_date", "value_gross_euro"},
        db_table="documents_invoices",
        db_column=key,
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
    from uuid import UUID

    from app.services.document_preview_engine import DocumentPreviewRequest, run_document_preview

    target_id = context.target_id or context.attachment_id
    doc_code = str(context.doc_type_code or "").strip()
    scope = str(context.scope or "").strip()
    if not target_id or not doc_code or scope not in {"stage-attachment", "committed-document"}:
        return dict(context.extra.get("prefill") or {})

    extra = dict(context.extra or {})
    result = run_document_preview(
        db,
        DocumentPreviewRequest(
            scope=scope,  # type: ignore[arg-type]
            target_id=UUID(str(target_id)),
            document_type_code=doc_code,
            entity_kind=context.entity_kind,
            prematch_entity_id=str(context.prematch_entity_id) if context.prematch_entity_id else None,
            prematch_label=str(extra.get("prematch_label") or "") or None,
            prematch_contact_id=str(extra.get("prematch_contact_id") or "") or None,
            mail_classification=str(extra.get("mail_classification") or "") or None,
            user_fields=dict(extra.get("fields") or {}),
            allow_llm_fallback=False,
            text_original=str(extra.get("text_original") or "") or None,
            text_german=str(extra.get("text_german") or "") or None,
        ),
    )
    return dict(result.prefill or {})


def build_submit_plan(payload: dict[str, Any], context: FormContext) -> SubmitPlan:
    return SubmitPlan(
        form_code=FORM_CODE,
        steps=[
            CommitStep(
                handler="commit_invoice_document",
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
