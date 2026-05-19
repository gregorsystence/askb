---
name: mailstage-sot-dashboard-mandants
overview: Stabilize Stage‑1 as mailbox-scan driven with `documents_email` as the only exclusion source, then implement the requested login/logout, dashboard, supplier/mandant UI/data changes, and invoice-term regex hardening.
todos:
  - id: login-dashboard-hard-redirect
    content: Force login success redirect to /dashboard and keep auth gating stable
    status: pending
  - id: logout-full-reset-and-kill
    content: Implement logout reset (client cache/session) and backend running stage process cleanup
    status: pending
  - id: dashboard-missing-expired-lists
    content: Extend DashboardPage with missing documents and expired certificates lists only
    status: pending
  - id: mandants-db-and-form-fields
    content: Add mandants columns (phone/tax/vat/email/first_name/last_name) and wire backend+frontend form
    status: pending
  - id: invoice-regex-dictionary-expansion
    content: Expand DE/EN/PL invoice/invoice-number/date regex dictionary and seed/update integration
    status: pending
  - id: stage1-sot-membership-hardening
    content: Enforce mailbox-scan-to-stage inclusion with documents_email-only exclusion and decoupled reload rebuild
    status: pending
  - id: md-rules-and-guard-lockdown
    content: Update mailstage rules and guard script to prevent recurring Stage-1 regressions
    status: pending
  - id: end-to-end-verification-gates
    content: Run migration, stage repro, dashboard, mandants, and logout/reset verification gates
    status: pending
isProject: false
---

# Stage-1 SoT + Dashboard/Mandants Plan

## Root-cause analysis summary (pre-plan)
- Stage-1 empties mainly from **persisted `run_id` + strict `run_id` list filter** after reload; this can hide valid staged items even when not committed.
- Additional regressions came from schema drift (`exclude_from_commit`) and non-SoT suppression branches.
- Contract must be: **mailbox scan is source**, and only entries present as committed in `documents_email` are excluded from Stage-1.

## Confirmed behavior to enforce
- Login success: always route to `/dashboard`.
- Protected high-blast files are explicitly approved for this scope.
- Stage-1 contract:
  - Stage list may reset on reload, but must rebuild from mailbox scan contract.
  - `documents_email` is target store after user commit.
  - Anything **not** in committed `documents_email` must not be hidden by extra “not staged” suppressors.

## Allowed change scope
- Frontend: `frontend/src/app/router.jsx`, `frontend/src/layouts/AppShell.jsx`, `frontend/src/pages/LoginPage.jsx`, `frontend/src/pages/DashboardPage.jsx`, `frontend/src/pages/EmailImportWizardPage.jsx`, `frontend/src/pages/MandantsPage.jsx`, `frontend/src/lib/api.js`
- Backend: `backend/app/api/routes/mail_stage.py`, `backend/app/services/email_stage.py`, `backend/app/api/routes/mandants.py`, `backend/app/models/mandant.py`, `backend/app/schemas/mandant.py`, `backend/alembic/versions/*`, `backend/app/services/invoice_policy_engine.py` (if needed for regex integration)
- Rules/guards: `.cursor/rules/mailstage-stage1-session-contract.mdc`, `.cursor/rules/mailstage-diagnostic-first.mdc`, `backend/scripts/check_mailstage_best_practice_guards.py`

## Implementation slices
1. **Login route hard redirect**
- Force post-login redirect to `/dashboard` (ignore `state.from`).
- Keep unauthorized access behavior unchanged.

2. **Logout hard reset**
- Clear auth + query cache + local Stage run/session state.
- Trigger backend run/process cleanup endpoint (`cancel-running`) on logout path.
- Ensure no stale client or server stage loops survive user logout.

3. **Dashboard page extension only**
- Keep existing dashboard structure; add two lists:
  - Missing documents
  - Expired certificates
- Reuse existing APIs (`/documents/matrix`, `/documents/contractor-certificate-status`) and derive list sections in-page.

4. **Mandants DB + form expansion**
- Add DB columns on `mandants`: `phone`, `tax_number`, `vat_id`, `email`, `first_name`, `last_name`.
- Extend model/schemas/routes for create/update/read/list payload parity.
- Update `/mandanten` edit form with new fields and save flow.

5. **Invoice terminology regex/dictionary hardening (DE/EN/PL)**
- Build expanded term/regex set for: invoice, invoice number, date formats.
- Integrate into existing buzzword/regex path (`document_value_buzzwords` + extraction usage), preserving deterministic priority order.
- Add migration-safe seed updates (idempotent) for new patterns.

6. **Stage-1 mandatory inclusion mechanism (decoupled guard)**
- Remove all non-SoT suppressors for list membership.
- Membership rule: mailbox scan candidate appears unless committed in `documents_email`.
- Decouple from linear run internals: list query must not depend on stale run-scoped state for visibility.
- Implement reload behavior that rehydrates from mailbox scan contract (not from transient session cache only).

7. **MD rules + guard enforcement**
- Update `.mdc` rules to lock the above contract in explicit terms.
- Extend `check_mailstage_best_practice_guards.py` with assertions for:
  - SoT suppression (`documents_email` only)
  - no extra not-staged hide branches
  - reload rebuild path present

8. **Verification gates**
- Migration upgrade + current head check.
- Stage repro gate:
  - full scan populates Stage-1
  - commit moves to `documents_email`
  - committed mail disappears from Stage-1
  - reload rebuild keeps non-committed mails visible.
- Dashboard smoke: both lists render with live data.
- Mandants CRUD smoke with new fields.
- Logout smoke: active run canceled, local state cleared, fresh login lands on `/dashboard`.
