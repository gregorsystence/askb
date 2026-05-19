# Mailstage Transparency Fix Report

- generated_at_utc: `2026-05-18T19:56:06Z`
- plan: `mailstage_transparency_fix_plan_e39943ac`
- status: `implemented`

## Root-Cause Findings Addressed

- Stage-1 empty-list risk from `LIMIT/OFFSET` before `documents_email` exclusion in list flow.
- Misleading API surface on `GET /mail-stage/items` still exposing legacy membership params.
- Destructive run-start default (`reset_stage=true`) causing avoidable staged-row wipes.
- OCR policy split across code paths instead of a single gate decision helper.
- Dashboard had no live data path for expiring/expired certificates.

## Implemented Changes (Plan Scope)

- `backend/app/services/email_stage.py`
  - Stage-1 list now builds visible stream after SoT exclusion and only then applies pagination.
  - Wired OCR gate through `should_run_vision(...)` in PDF analysis path.
- `backend/app/api/routes/mail_stage.py`
  - Removed legacy list params from route signature (`run_id`, `include_processed`, `ready_only`, `matching_status`).
- `backend/app/schemas/email_stage.py`
  - Set `EmailStageRunStartRequest.reset_stage` default to `false`.
- `frontend/src/pages/EmailImportWizardPage.jsx`
  - Start-run uses non-destructive `reset_stage: false`.
  - Added explicit Ready-vs-live semantics note and zero-row filter reset action.
- `.cursor/rules/mailstage-stage1-session-contract.mdc`
  - Hardened with API-contract and exclusion-before-pagination SHALL/SHALL-NOT clauses.
- `backend/scripts/check_mailstage_best_practice_guards.py`
  - Added assertions for list-route contract shape, exclusion-before-pagination marker, reset default hardening, and OCR gate marker.
- `backend/app/services/document_import.py`
  - Added `expiring_certificates_dashboard(...)` for flat expiring/expired certificate feed.
- `backend/app/api/routes/documents.py`
  - Added `GET /documents/dashboard/expiring-certificates`.
- `frontend/src/lib/api.js`
  - Added `documentsApi.expiringCertificates(params)`.
- `frontend/src/pages/DashboardPage.jsx`
  - Added live “Ablaufende Scheine” table with status marker, contractor, certificate, expiry, and mailto shortcut text.

## Acceptance Gates (Executed)

- G1 Stage-1 SoT + membership drift checks: `PASS`
- G2 No runId persistence/list coupling reintroduction: `PASS`
- G3 Ingest no hard-delete regression: `PASS`
- G4 Text-first/OCR gate compliance checks: `PASS`
- G5 Dashboard expiring-cert endpoint + UI buildability: `PASS`
- G6 Guard script regression tripwires active: `PASS`

## Verification Evidence

- `python scripts/check_mailstage_best_practice_guards.py` -> `contract_checks_failed: 0`
- `python -m py_compile ...` (all touched backend modules) -> `PASS`
- `python -c "expiring_certificates_dashboard(...)"` -> `count_items: 27`, `counts: {'expired': 23, 'soon': 4}`
- `npm run build` (frontend) -> `PASS`

## Residual Risks

- Existing database content quality can still affect real-world Stage-1 counts (data issue, not contract drift).
- Dashboard mail action depends on contractor email presence; rows without email remain non-clickable by design.
- Repository still contains unrelated pre-existing dirty changes outside this plan scope.
