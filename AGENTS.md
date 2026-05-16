# ASKB Agent Working Agreement

This repository uses strict scope control.

## Non-negotiable rules

- Only change files that are explicitly authorized by the user request.
- Do not touch unrelated pages, routes, or shared infrastructure "just because it is convenient".
- If a needed fix crosses scope boundaries, stop and ask for explicit approval first.

## Protected high-blast paths

Do not edit these unless the user explicitly names them:

- `frontend/src/app/router.jsx`
- `frontend/src/app/navigation.js`
- `frontend/src/layouts/AppShell.jsx`
- `frontend/src/components/ui/*`
- `frontend/src/styles/*`
- `backend/app/core/*`

## ASKB domain guard

- Requests for `Klassifizierung` / mail-stage work do **not** authorize changes in:
  - `frontend/src/pages/SubunternehmerPage.jsx`
  - `frontend/src/pages/DocumentsPage.jsx`
- Requests for one feature area must not alter another feature area without explicit approval.

## Delivery checklist

Before finalizing any task:

1. Confirm changed files match the approved scope.
2. Confirm no protected shared path changed without approval.
3. Run relevant smoke/build checks for the touched scope.
