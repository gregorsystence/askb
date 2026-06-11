"""Construction Plan (Pläne) form — field keys for documents_projects storage.

Maps the plan titelblock fields to the documents_projects table columns:
  sheet_no    → reference_no
  project_ref → notes
  issue_date  → valid_from

Entity matching: entity_kind = "kunde" (IFT GmbH sends plans to ASKB).
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.forms.types import CommitStep, FormContext, FormField, FormModule, FormValidation, SubmitPlan

FORM_CODE = "construction_plan"

LABELS: dict[str, str] = {
    "sheet_no": "Blatt-Nr. (Sheet No.)",
    "revision_no": "Revisions-Nr. (Revision No.)",
    "project_ref": "Projektbezeichnung (Sheet Name)",
    "issue_date": "Blattdatum (Sheet Date)",
    "notes": "Notizen",
}

# Fields directly persisted via document_meta_manual → documents_projects
COLUMN_FIELDS: list[str] = [
    "sheet_no",
    "revision_no",
    "project_ref",
    "issue_date",
]

FIELD_ORDER: list[str] = [*COLUMN_FIELDS, "notes"]
DATE_FIELDS = {"issue_date"}


def _field_type(key: str) -> str:
    if key in DATE_FIELDS:
        return "date"
    return "text"


FIELDS: list[FormField] = [
    FormField(
        key=key,
        label_de=LABELS.get(key, key),
        type=_field_type(key),  # type: ignore[arg-type]
        required=False,
        db_table="documents_projects",
        db_column=None,  # written via document_meta_manual, not direct columns
    )
    for key in FIELD_ORDER
]


def validate(payload: dict[str, Any], context: FormContext) -> FormValidation:
    del context, payload
    return FormValidation(valid=True, errors={})


def build_prefill(db: Session, context: FormContext) -> dict[str, Any]:
    del db
    meta = dict((context.extra or {}).get("document_meta_manual") or {})
    return {
        "sheet_no": meta.get("sheet_no") or meta.get("document_number"),
        "revision_no": meta.get("revision_no"),
        "project_ref": meta.get("project_ref") or meta.get("notes"),
        "issue_date": meta.get("issue_date") or meta.get("valid_from"),
        "notes": meta.get("notes"),
    }


def build_submit_plan(payload: dict[str, Any], context: FormContext) -> SubmitPlan:
    # Map form fields → document_meta_manual keys expected by _sync_document_project_from_stage_item
    meta: dict[str, Any] = {}
    if payload.get("sheet_no"):
        meta["document_number"] = payload["sheet_no"]
        meta["sheet_no"] = payload["sheet_no"]
    if payload.get("revision_no"):
        meta["revision_no"] = payload["revision_no"]
    if payload.get("project_ref"):
        meta["notes"] = payload["project_ref"]
        meta["project_ref"] = payload["project_ref"]
    if payload.get("issue_date"):
        meta["valid_from"] = payload["issue_date"]
        meta["issue_date"] = payload["issue_date"]
    if payload.get("notes"):
        meta["notes"] = payload["notes"]

    return SubmitPlan(
        form_code=FORM_CODE,
        steps=[
            CommitStep(
                handler="commit_document_project",
                payload={
                    "user_fields": payload,
                    "document_meta_manual": meta,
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
