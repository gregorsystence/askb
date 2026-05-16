# ASKB Strict Scope Boundaries

This document is binding for all implementation work in this repository.

## Core Principle

- Default deny: if a file/module/route is not explicitly approved in the current request scope, it must not be changed.
- Existing lists, existing flows, and already implemented behavior outside the approved scope must not be modified.
- Cross-feature linking must be minimized. Prefer local, feature-scoped logic over shared cross-domain wiring.

## Mandatory Scope Header Per Task

Every task must start with an explicit scope block:

- Allowed files/routes/modules
- Explicitly blocked files/routes/modules
- Shared/high-blast files (if any) and why they are required

If this scope block is missing, implementation must stop until scope is clarified.

## Hard Rules

1. No drive-by changes (formatting, refactors, renames, dependency updates) outside approved scope.
2. No edits in blocked areas without explicit approval in the same request.
3. If a shared file is unavoidable:
   - explain why it is required,
   - request explicit approval,
   - keep the change minimal and isolated.
4. Preserve backward compatibility of unaffected existing lists/flows.
5. Prefer feature-local services/components/helpers to avoid new cross-coupling.

## Protected High-Blast Paths

Do not edit unless explicitly approved in the same request:

- `frontend/src/app/router.jsx`
- `frontend/src/app/navigation.js`
- `frontend/src/layouts/AppShell.jsx`
- `frontend/src/components/ui/*`
- `frontend/src/styles/*`
- `backend/app/core/*`

## ASKB Domain Isolation

- Work on `Klassifizierung` / Inbox / mail-stage does not authorize changes to:
  - `frontend/src/pages/SubunternehmerPage.jsx`
  - `frontend/src/pages/DocumentsPage.jsx`
- Work on one feature area must not modify another area without explicit approval.

## Completion Checklist

- All changed files are inside approved scope.
- No protected/high-blast file changed without explicit approval.
- Relevant smoke/build checks for touched scope pass.
