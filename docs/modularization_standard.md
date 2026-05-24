# Mail-Stage Modularization Standard

Human reference for `.cursor/rules/mailstage-modularization-standard.mdc`.

## Directory structure (target)

```
backend/app/forms/
  __init__.py
  registry.py
  types.py
  invoice_data.py
  schein_data.py
  add_account_data.py
  add_contact_data.py
  orchestrator.py

frontend/src/forms/
  registry.ts
  types.ts
  invoice_form.ts
  schein_form.ts
  account_form.ts
  contact_form.ts
```

Existing renderer (keep): `frontend/src/features/document-forms/DocumentFormRenderer.jsx`

## FormModule contract (backend)

Each `*_data.py` exports:

| Export | Type |
|--------|------|
| `FORM_CODE` | `str` — same in frontend TS |
| `FIELDS` | `list[FormField]` |
| `validate(payload, context)` | → `FormValidation` |
| `build_prefill(db, context)` | → `dict` |
| `build_submit_plan(payload, context)` | → `SubmitPlan` |

## Context scopes

`stage_attachment`, `committed_document`, `import_candidate`, `entity_edit`, `stage_item_mail`

## Migration matrix

| Flow | File | Remove | Use |
|------|------|--------|-----|
| Email-Importer Invoice | `EmailImportWizardPage.jsx` | `STRICT_FINALIZE_FIELDS` | `invoice_form.ts` |
| Reclassify | `ReclassifyDialog.jsx` | local schema | `forms` API |
| Committed Invoices | `DocumentsInvoicesPage.jsx` | `buildEditableFields()` | `invoice_form.ts` |
| SharePoint Schein | `ContractorReviewBoard.jsx` | inline schein fields | `schein_form.ts` |

## New doc-type checklist

1. Bool module `matchers/{type}_bool.py` with `evaluate(ctx) -> Decision`
2. Register in `route.py` → `evaluate_for_doctype`
3. Form module backend + frontend with same `form_code`
4. Commit handler in `commit_route.py`
5. `document_types.storage_data_table` seed/migration
6. Smoke script
7. `email_stage.py` orchestration only — no inline heuristics

## UX rule

Extend only — no table/expand rebuild without user approval.
