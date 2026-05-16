# Documents Refactor Runbook

## 1) Dependency Map (`documents`)

### Direct FK dependencies to `documents.id`
- `backend/app/models/document_invoice.py` -> `documents_invoices.document_id`
- `backend/app/models/billing_run.py` -> `billing_run_files.document_id`
- `backend/app/models/customer_timesheet_entry.py` -> `customer_timesheet_entries.source_document_id`
- `backend/app/models/subcontractor_invoice_entry.py` -> `subcontractor_invoice_entries.source_document_id`

### Services and routes coupled to `Document`
- `backend/app/services/document_import.py`
- `backend/app/services/email_stage.py`
- `backend/app/services/document_invoices.py`
- `backend/app/api/routes/documents.py`
- `backend/app/api/routes/mail_stage.py`

### Frontend API consumers
- `frontend/src/lib/api.js` (`documentsApi`, `emailStageApi`)
- `frontend/src/pages/EmailImportWizardPage.jsx`

## 2) Cutover Plan (`documents` -> `documents_su_nachweise`)

Current release keeps table name `documents` for compatibility and stability.

### Phase A (now, non-breaking)
- Keep physical table and API path `/documents/*` unchanged.
- Tighten domain behavior in services:
  - invoices always mirrored to `documents_invoices`.
  - Stage invoice operations use invoice-only filters where needed.
- Add compatibility metadata (`document_types.file_format`) for future routing/conversion logic.

### Phase B (planned maintenance window)
1. Create new table `documents_su_nachweise` with same PK and constraints.
2. Copy rows from `documents` where document type belongs to SU-Nachweis domain.
3. Retarget FK references by domain:
   - SU-Nachweis FKs -> `documents_su_nachweise.id`
   - invoice/timesheet references remain on domain-specific tables.
4. Keep `/documents/*` endpoints as alias-compat layer during transition.
5. Add dedicated endpoints for SU-Nachweise and migrate frontend gradually.
6. Remove alias endpoints only after frontend and jobs are fully switched.

### Why no hard rename in-place now
- High blast radius across multiple FK consumers and existing API contracts.
- Avoids breaking history-sensitive migrations and ongoing Stage workflows.

## 3) Migration/Restart/Smoke Sequence

1. Apply migrations:
   - `alembic upgrade head`
2. Seed/backfill:
   - `python -m app.seed.seed`
3. Restart services:
   - backend API
   - frontend dev/proxy service
4. Stage recovery actions:
   - run soft reset endpoint
   - run bulk reclassification endpoint (`full_scan=true`)
5. Smoke checks:
   - stage list loads, no `Multiple rows` error
   - invoice-only batch confirm/commit works
   - attachment list shows broken state for missing files
   - archive list remains separated from staged list
   - document types endpoint returns `file_format`

## 4) Success Criteria
- No `Multiple rows were found` failures in Stage flow.
- Full scan reclassifies existing staged items idempotently.
- Missing attachment files are visible as broken, with repair attempt path.
- Invoices are consistently persisted via `documents_invoices`.
