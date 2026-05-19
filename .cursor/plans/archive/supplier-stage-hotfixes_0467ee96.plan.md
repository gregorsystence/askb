---
name: supplier-stage-hotfixes
overview: Fix the supplier list/layout regressions, restore right-side overlapping Batch sidebar behavior, and remove Stage-1 blocking from missing `exclude_from_commit` column by making schema/runtime compatibility robust.
todos:
  - id: repair-exclude-column-and-migration-head
    content: Add/repair migration for missing exclude_from_commit columns and ensure single-head upgrade
    status: completed
  - id: stage-file-fallback-nonblocking
    content: Implement local-first then download fallback without blocking Stage-1 list
    status: completed
  - id: stage-membership-documents-email-only
    content: Enforce Stage-1 suppression only by committed documents_email state and update guards
    status: completed
  - id: suppliers-desktop-layout-4up
    content: Implement 4-per-row desktop cards and left address block + two-column detail formatting
    status: completed
  - id: suppliers-edit-order-and-label
    content: Reorder supplier edit form fields and rename category label only
    status: completed
  - id: batch-sidebar-overlap-restore
    content: Restore right overlapping batch sidebar behavior on Stage-1 page
    status: completed
  - id: run-hotfix-verification-gates
    content: Run migration/UI/API checks and produce concise acceptance results
    status: completed
isProject: false
---

# Supplier UI + Stage-1 Blocking Hotfix Plan

## Scope (explicit allow-list)
- Backend:
  - `backend/app/services/email_stage.py`
  - `backend/app/api/routes/mail_stage.py`
  - `backend/app/models/mail_stage.py`
  - `backend/alembic/versions/*` (new repair migration + head merge check)
  - `backend/scripts/check_mailstage_best_practice_guards.py`
  - `.cursor/rules/mailstage-stage1-session-contract.mdc`
  - `.cursor/rules/mailstage-diagnostic-first.mdc`
- Frontend:
  - `frontend/src/pages/SuppliersPage.jsx`
  - `frontend/src/pages/EmailImportWizardPage.jsx`
  - `frontend/src/layouts/AppShell.jsx`
  - `frontend/src/lib/api.js`

## Implementation steps
1. **Fix Stage-1 hard blocker (`exclude_from_commit` missing column)**
- Add a DB compatibility migration that safely adds missing `mail_stage_attachments.exclude_from_commit` and `exclude_reason_code` when absent.
- Ensure migration graph is single-head and deploy-safe (merge head if needed).
- In Stage attachment query/read path, avoid hard failure if old schema is still in rollout window (runtime guard to degrade gracefully).

2. **Attachment fallback policy (as clarified)**
- Implement deterministic file behavior:
  - If local stage file exists: use local file (no download).
  - If local stage file missing: trigger remote download path and continue processing/listing.
  - Do not block the full Stage-1 list just because one attachment is missing locally.
- Keep diagnostics visible in logs/reason codes without stopping batch visibility.

3. **Restore Stage-1 inclusion contract**
- Re-assert in service logic and checks:
  - Stage visibility is blocked **only** when email already exists in `documents_email` as committed.
  - Remove/disable any additional stage-side blockers that suppress list entries.
- Update MD/rules guard text accordingly to prevent regressions.

4. **Supplier list desktop layout changes**
- Left block: show address block in required visual order, no labels in first block:
  - `Firma`
  - `Vorname Nachname`
  - `Straße Hausnummer`
  - `PLZ Ort`
- Leave one blank spacer row after address block.
- Render all remaining fields as two-column key/value rows.
- Resize address cards/boxes so **4 items per row** on desktop breakpoint.

5. **Supplier edit form ordering + label update**
- Reorder fields in edit form to:
  - `Vorname`, `Nachname`, then other fields.
- Keep category functionality unchanged; **only rename field label** per your instruction.

6. **Batch status UX rollback (sidebar behavior)**
- Revert Batch status from top strip to right sidebar behavior.
- Sidebar must overlap Stage-1 content when opened (floating panel behavior), with open/close toggle preserved.

7. **Verification gates**
- Backend:
  - migration upgrade check
  - open Stage-1 list + attachment list on previous failing item id (no `UndefinedColumn`)
  - confirm non-blocking behavior when one attachment file missing locally
- Frontend:
  - supplier grid desktop shows 4 cards/row
  - left info block and two-column details render as specified
  - edit form order and renamed label confirmed
  - Batch sidebar overlaps Stage-1 list when opened
- Contract checks:
  - update guard script output and ensure rules mention the exact Stage-1 blocker contract (`documents_email` only).
