# ASKB Agent Working Agreement

This repository uses strict scope control.

## Non-negotiable rules

- Only change files that are explicitly authorized by the user request.
- Do not touch unrelated pages, routes, or shared infrastructure "just because it is convenient".
- If a needed fix crosses scope boundaries, stop and ask for explicit approval first.
- Existing lists and existing built flows are protected from incidental edits outside explicit scope.
- Minimize cross-feature coupling: prefer local feature logic over broad/shared cross-links.
- Project plans live only in `.cursor/plans/` inside this repo (see `.cursor/rules/askb-plan-location.mdc`).

## Mandatory scope declaration

Every implementation task must begin with an explicit scope declaration:

- Allowed files/routes/modules
- Explicitly blocked files/routes/modules
- Shared/high-blast files (if any) with reason and approval status

If scope is missing, implementation must pause and request clarification.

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
4. Confirm existing unaffected lists/flows were not changed.

## Runtime safety (shared server)

- ASKB frontend dev server must use port `5195` (not `5173`).
- Never use broad kill patterns such as `pkill -f vite` or `pkill -f uvicorn` on this shared host.
- For process restarts, target only explicit service names or exact process paths for this repository.
- Before and after runtime changes, verify that shared Mentioscale instances remain reachable.
