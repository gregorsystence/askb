---
name: mailstage-storage-hardening
overview: Refactor Mail/Invoice persistence to be strictly routing-table driven, stabilize Stage-1 reload invariants, and move Batch-Status UX into top navigation with guarded rollout. Resolve migration drift (`exclude_from_commit`) and codify non-regression rules/tests.
todos:
  - id: routing-canonicalization
    content: Enforce single-source storage routing resolver from document_types across all backend read/write paths
    status: completed
  - id: invoice-decouple-documents
    content: Refactor invoice persistence to remove mandatory documents-table dependency
    status: completed
  - id: subunternehmer-filter-documents-only
    content: Enforce documents-only routing filter for subcontractor document list
    status: completed
  - id: seed-email-document-types
    content: Add and seed emailcustomers/emailsuppliers/emailcontractors -> documents_email
    status: completed
  - id: stage1-reload-invariant
    content: Implement reload-stable Stage-1 batch list invariant and linear classification ordering
    status: completed
  - id: batch-status-topnav-relayout
    content: Move Batch-Status toggle to topnav gear and status strip below nav with 25-char message ID display
    status: completed
  - id: no-silent-fallback-stage-files
    content: Remove silent fallback behavior for stage attachment/document reference failures and enforce explicit local-stage-storage-first contract
    status: pending
  - id: migration-graph-repair
    content: Fix exclude_from_commit schema mismatch and merge divergent alembic heads
    status: completed
  - id: mdc-guardrails-update
    content: Update mailstage .mdc rules with binding regression and routing contracts
    status: completed
  - id: contract-enforcement-workflow
    content: Add binding contract + mandatory guard scripts/checklist so invariants cannot regress unnoticed
    status: pending
  - id: acceptance-and-db-gates
    content: Run migration, smoke, DB-route, and UI acceptance gates and capture outputs
    status: completed
isProject: false
---

# Mailstage Storage + Stage-1 Stabilization Plan (Updated)

## Agreed scope and decisions
- You approved the full protected UI scope: `frontend/src/layouts/AppShell.jsx`, `frontend/src/app/navigation.js`, `frontend/src/app/router.jsx`, plus `frontend/src/pages/EmailImportWizardPage.jsx`.
- You chose the hard variant: invoices must be decoupled from `documents` base rows (full DB refactor).
- I will also update rules under `.cursor/rules/*` as requested.

## Implementation slices

### 1) Enforce strict storage routing as single source of truth
- Use `document_types` storage mapping as the only binding persistence router for **every** document flow (no hardcoded branching by type family).
- Remove compatibility/fallback branches that bypass routing decisions.
- Add one central resolver used by all write/read paths; all endpoints/services must call this resolver.
- Touchpoints:
  - [backend/app/models/document.py](/root/askb/backend/app/models/document.py)
  - [backend/app/api/routes/documents.py](/root/askb/backend/app/api/routes/documents.py)
  - [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
  - [backend/alembic/versions](/root/askb/backend/alembic/versions)

### 2) Full invoice persistence refactor (remove `documents` dependency)
- Change invoice persistence contract so invoice files/metadata are stored only in route-target storage (no `documents` row required).
- Refactor `document_invoices` schema and service flows that currently require `document_id -> documents.id`.
- Replace all invoice file lookup/copy code that currently reads `Document.file_path`.
- Add migration(s) with data transition for existing rows.
- Touchpoints:
  - [backend/app/models/document_invoice.py](/root/askb/backend/app/models/document_invoice.py)
  - [backend/app/services/document_invoices.py](/root/askb/backend/app/services/document_invoices.py)
  - [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
  - [backend/app/api/routes/documents_invoices.py](/root/askb/backend/app/api/routes/documents_invoices.py)
  - [backend/alembic/versions](/root/askb/backend/alembic/versions)

### 3) Subunternehmer list strict filter (`documents` only)
- Enforce server-side filtering so subcontractor document list only returns types with route value `documents`.
- Keep invoice data visible only via invoice-specific endpoints/lists.
- Touchpoints:
  - [backend/app/api/routes/documents.py](/root/askb/backend/app/api/routes/documents.py)
  - [frontend/src/pages/SubunternehmerPage.jsx](/root/askb/frontend/src/pages/SubunternehmerPage.jsx)

### 4) Add required `document_types` entries for email-storage routing
- Seed/migrate three types with storage route to `documents_email`:
  - `emailcustomers`
  - `emailsuppliers`
  - `emailcontractors`
- Ensure enum/model/seed consistency and idempotent seed behavior.
- Touchpoints:
  - [backend/app/models/_base.py](/root/askb/backend/app/models/_base.py)
  - [backend/app/seed/seed.py](/root/askb/backend/app/seed/seed.py)
  - [backend/alembic/versions](/root/askb/backend/alembic/versions)

### 5) Stage-1 non-regression fix: reload must not empty batch list
- Define and implement invariant: Stage-1 list is batch-backed and reload-stable until explicit clear/next batch policy.
- Remove fragile coupling causing “filled during run, empty after reload” behavior.
- Persist/restore run context or use deterministic batch query source; keep linear ordering by classification sequence.
- Add hard regression checks in backend + frontend.
- Touchpoints:
  - [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
  - [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py)
  - [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
  - [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js)

### 6) Remove silent fallback on stage file/document references
- For failures like `document_id, mail_stage_attachments.is_duplicate, ...`, do not apply hidden fallback behavior that masks schema/runtime errors.
- Introduce explicit contract behavior:
  - if stage attachment file exists locally in stage storage: load from local stage storage only,
  - if not local: return explicit typed error/state (no implicit fallback chain),
  - future path for optional fallback remains feature-flagged and off by default.
- Add diagnostics so these failures are visible immediately in API/UI and logs.
- Touchpoints:
  - [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
  - [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py)
  - [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)

### 7) Batch-Status UX relocation
- Move open/close trigger into top navigation as gear next to user area.
- Render batch status strip directly below top navigation (not floating right panel).
- Limit displayed current message ID in batch status to 25 chars (display-only truncation).
- Touchpoints:
  - [frontend/src/layouts/AppShell.jsx](/root/askb/frontend/src/layouts/AppShell.jsx)
  - [frontend/src/app/router.jsx](/root/askb/frontend/src/app/router.jsx)
  - [frontend/src/app/navigation.js](/root/askb/frontend/src/app/navigation.js)
  - [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)

### 8) Fix `exclude_from_commit` production break + migration graph health
- Resolve the `UndefinedColumn mail_stage_attachments.exclude_from_commit` issue by repairing migration graph and schema state.
- Add a merge migration for divergent heads and enforce single-head upgrades.
- Add startup/acceptance check that critical stage columns exist before runtime paths execute.
- Touchpoints:
  - [backend/alembic/versions](/root/askb/backend/alembic/versions)
  - [backend/app/models/mail_stage.py](/root/askb/backend/app/models/mail_stage.py)
  - [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)

### 9) Rules hardening (`.mdc`) for permanent guardrails
- Update mailstage rules with explicit non-regression clauses:
  - Stage-1 reload persistence invariant
  - Routing-only persistence decisions via `document_types` as single source of truth
  - no silent fallback for stage attachment/document reference failures
  - mandatory verification gates whenever mail classification code changes
  - batch-status placement/ID truncation UX contract
- Touchpoints:
  - [/.cursor/rules/mailstage-stage1-session-contract.mdc](/root/askb/.cursor/rules/mailstage-stage1-session-contract.mdc)
  - [/.cursor/rules/mailstage-diagnostic-first.mdc](/root/askb/.cursor/rules/mailstage-diagnostic-first.mdc)
  - [/.cursor/rules/mailstage-ocr-only-when-no-text.mdc](/root/askb/.cursor/rules/mailstage-ocr-only-when-no-text.mdc)

### 10) Binding contract + anti-regression workflow (so requirements do not get lost)
- Create one binding contract file for this page/flow with versioned invariants and mandatory acceptance criteria.
- Wire a lightweight pre-merge check script that fails if contract-critical assertions are broken (Stage-1 reload behavior, routing resolver usage, fallback policy).
- Add a “mailstage contract checklist” to completion criteria for any change touching mail classification/stage routes/UI.
- Touchpoints:
  - [/.cursor/rules/mailstage-stage1-session-contract.mdc](/root/askb/.cursor/rules/mailstage-stage1-session-contract.mdc)
  - [backend/scripts/check_mailstage_best_practice_guards.py](/root/askb/backend/scripts/check_mailstage_best_practice_guards.py)
  - [backend/scripts/mailstage_final_acceptance_report.py](/root/askb/backend/scripts/mailstage_final_acceptance_report.py)

## Verification gates (must pass before close)
- Alembic: single head, clean upgrade on empty DB and current DB snapshot.
- Backend smoke: Stage-1 run -> classify -> reload -> list unchanged per invariant.
- Data-routing audit: all write/read persistence decisions go through the central routing resolver.
- Strict fallback audit: no hidden fallback path for `document_id/is_duplicate/stage-attachment` reference failures.
- UI smoke: gear toggle in topnav, strip below nav, message ID truncates to 25 chars.
- DB checks: `document_types` contains the 3 new email types mapped to `documents_email`.
- Regression script outputs updated in `backend/scripts/output/*` for traceability.
