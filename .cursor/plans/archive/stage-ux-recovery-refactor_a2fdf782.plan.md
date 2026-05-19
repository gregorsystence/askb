---
name: stage-ux-recovery-refactor
overview: Restore Stage list UX reliability (expand/actions/PDF/forms), re-establish strict Stage-vs-Archive visibility rules for the current run, and reduce commit-path complexity so heuristic work cannot accidentally alter archive state.
todos:
  - id: p1-stage-hide-committed
    content: Stage-1 Vertrag hartsetzen: committed Einträge niemals in der Arbeitsliste anzeigen.
    status: pending
  - id: p2-archive-session-only
    content: Archivvertrag auf aktuellen UI-Session-Run begrenzen und Stage-basierte Ableitungen entfernen.
    status: pending
  - id: p3-invoice-date-e2e
    content: invoice_date im Klassifizierungs-/Matching-Flow und Formularen End-to-End integrieren.
    status: pending
  - id: p4-priority-invoice-fields
    content: Priority-1-Regeln für invoice_date und invoice_nr im Heuristikpfad umsetzen.
    status: pending
  - id: p5-db-columns-audit
    content: DB-Schema-Audit und fehlende Spalten/Migrationen für Dateinamen, invoice_date, Matching-Metadaten ergänzen.
    status: pending
  - id: p6-subunternehmer-address-fallback
    content: Bei fehlender Subunternehmer-Adresse textread-basierten Adress-Fallback mit Reason-Codes einführen.
    status: pending
  - id: p7-matching-codes-table
    content: Neue DB-Tabelle für document_matching_codes (Synonyme für Prio-1-Felder) einführen und in Heuristik nutzen.
    status: pending
  - id: p8-regression-gates
    content: Abnahme- und Stop-Gates für Stage/Archiv/Heuristik verbindlich machen.
    status: pending
isProject: false
---

# Stage UX Recovery + Commit Path Simplification

## Plan-Anpassung (deine 7 Punkte)

### 1) Committed verschwinden nicht aus Stage-1
- **Ursache**: Stage-1 und UI-Filter arbeiten teilweise doppelt (Backend liefert run-scoped zu breit, UI filtert nachgelagert).
- **Fix-Plan**:
  - Stage-Read im Backend auf reine Arbeitszustände begrenzen.
  - UI entfernt committed strikt und ohne versteckte Override-Pfade.

### 2) Archiv nur aktueller Batch, keine Stage-Listen-Ableitung
- **Entscheidung**: **strict_current_session** (von dir bestätigt).
- **Fix-Plan**:
  - Archiv nur für aktiven UI-Session-Run.
  - Ohne Session-Run: Archiv leer.
  - Stage-basierte Ableitungen für Archivlisten entfernen.

### 3) Rechnungsdatum fehlt in Klassifizierung/Matching-Form
- **Ursache**: Backend kann `invoice_date`, Frontend-Form bindet es nicht konsistent.
- **Fix-Plan**:
  - `invoice_date` in Wizard-Formfelder + Submit-Payload + Readback aufnehmen.
  - End-to-End durchgängig in Stage->Preview->Upsert.

### 4) Prio-Klassifizierungen Rechnung (`invoice_date`, `invoice_nr`) fehlen
- **Fix-Plan**:
  - Priority-1-Extraktion für beide Felder vor nachrangigen Heuristiken erzwingen.
  - Konflikte/Mehrdeutigkeiten mit klaren reason-codes markieren.

### 5) DB-Spalten für Dateinamen/Rechnungsdatum prüfen
- **Fix-Plan**:
  - Schema-Audit dokumentieren (vorhanden/fehlend).
  - Fehlende Spalten per Alembic ergänzen (inkl. Backfill-Plan, falls nötig).

### 6) Subunternehmer-Adresse bleibt leer statt Textread-Fallback
- **Fix-Plan**:
  - Adressextraktion aus Textread verpflichtend, wenn Stammdatenlücke erkannt wird.
  - Trefferqualität + Quelle + Fallback-Grund persistent speichern.

### 7) Neue Tabelle `document_matching_codes`
- **Entscheidung**: **neue Tabelle jetzt** (von dir bestätigt).
- **Fix-Plan**:
  - Neue Mapping-Tabelle für Synonyme/Varianten (`invoice_nr`, `invoice_date`, etc.).
  - Seed für Varianten wie `Rechnungsnr`, `Belegnr`, `Belegnummer`, `Faktura Nr`.
  - Heuristik liest zentral aus Tabelle statt verteilter harter Listen.

### Abnahme-Definition
- Stage-1: keine committed Zeile in Arbeitssicht.
- Archiv: nur committed des aktuellen Session-Runs.
- `invoice_date` + `invoice_nr` sichtbar, extrahiert, speicherbar und mit reason-codes nachweisbar.
- Subunternehmer-Adresse wird bei Lücke textread-basiert gefüllt oder sauber als fehlend mit Grund markiert.

## Root-Cause-Analyse (warum das passiert ist)
- **Scope-Vermischung**: Heuristik-/Klassifizierungsänderungen und UX-Interaktionen wurden parallel geändert, ohne harte Trennung der Änderungsarten.
- **Zu viele Commit-Semantiken**: `confirm`, `confirm-batch`, `commit-batch` führen faktisch in denselben Commit-Kernpfad; dadurch entsteht Bedien- und Implementierungsambiguität.
- **Fehlende UX-Invarianten als Sperre**: Es gab keine verpflichtende Regel „Essenzielle Funktionen der Stage-Liste müssen immer direkt erreichbar bleiben“ (Expand, Actions, PDF, Formulare).
- **Fehlende Session-/Projektions-Hard-Gates**: Stage- und Archiv-Sichtvertrag wurde nicht als unverhandelbarer Vertrag mit Fail-Fast-Prüfung implementiert.
- **Fehlende Change-Governance im Verlauf**: Kritische Änderungen (Commit-Pfade, Expand-Verhalten, Sichtfilter) wurden ohne stabile Sicherheits-Checkliste fortgeschrieben.

## Was künftig verhindert werden muss
- **Nie wieder impliziter Commit-Pfad**: Commit nur über einen expliziten, manuell ausgelösten Pfad.
- **Keine UX-Nebenwirkungen bei Heuristik-Änderungen**: Wenn Heuristik geändert wird, dürfen Stage-Interaktionen nicht verändert werden.
- **Keine stillen Sichtfilter**: Jede Filterung muss sichtbar und absichtsvoll sein; keine versteckenden Nebenbedingungen.

## Analysis Findings
- **Expand regression introduced by interaction change**: row-level expand was replaced with a tiny toggle button, so users miss the only control and perceive details/actions/PDF/forms as broken.
  - Current behavior is in [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx) (`tr` no longer toggles; only `▸/▾` button toggles).
- **Critical features are gated behind `expandedId`**: takeover actions (`create_subunternehmer` etc.), attachment/PDF area, and metadata editors render only when expanded.
  - Same file, guarded by repeated `expandedId === row.id` blocks.
- **Stage/Archive projection drift**:
  - Stage query is run-scoped and now returns full run rows with `ready_only: false`.
  - Archive query depends on `effectiveRunFilter`; if run context is lost, archive can show broader data than “current batch only”.
  - Relevant files: [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx), [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py).
- **Commit-path sprawl is real**: three API entry points perform commit-like transitions (`confirm`, `confirm-batch`, `commit-batch`) and all end in `_commit_stage_item_strict`.
  - Relevant files: [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py), [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py).

## Refactoring Goals (UX-first + Safety)
- Restore “can always open row details instantly” behavior.
- Ensure Stage list never hides essential controls during manual correction workflows.
- Enforce projection contract:
  - Stage list = active run worklist for manual processing (non-committed rows only in default operator mode).
  - Archive = only committed rows from the active run/batch session.
- Reduce accidental commit risk by converging to a single explicit commit path in UI.
- Introduce process-level guardrails so this class of regression cannot recur.

## Scope-Locked Files
- [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
- [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py)
- [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
- [backend/app/schemas/email_stage.py](/root/askb/backend/app/schemas/email_stage.py) (only if response contract needs narrow schema updates)

## Implementation Plan
1. **Restore row expansion ergonomics (no hidden essential controls)**
   - Re-enable full-row expand/collapse interaction while preserving `stopPropagation` for inputs/selects/buttons.
   - Keep explicit chevron as secondary control, not exclusive control.
   - Ensure expanded row remains open across query refreshes unless the item truly disappears from the filtered Stage set.

2. **Stabilize detail-panel availability for correction workflow**
   - Guarantee that takeover actions (`create_subunternehmer`, `link_entity`, invoice/document editors, attachment/PDF panel) stay reachable once expanded.
   - Prevent unintended closure during copy/paste and field editing in overlays/forms.

3. **Reassert Stage/Archive projection contract**
   - Stage list operator default: hide `already_committed` rows from primary working view.
   - Add explicit optional diagnostic view for committed rows only if needed, clearly labeled.
   - Archive list must be strictly tied to active run context; when no run context exists, show empty-by-contract (session contract), not mixed historical archive rows.

4. **Commit path simplification (risk reduction)**
   - Backend: keep one canonical commit operation path; deprecate/guard duplicate aliases (`confirm*` vs `commit-batch`) to avoid semantic ambiguity.
   - Frontend: operator controls expose one explicit manual commit path; remove competing “confirm means commit” UX ambiguity.
   - Add hard user-facing messaging that commits are manual only.

5. **Regression verification checklist (must pass before release)**
   - Expand row by clicking anywhere on row body (except interactive controls).
   - `create_subunternehmer` reachable and stable while editing/copying.
   - Attachment list + PDF preview + document/invoice editors load in expanded row.
   - Stage view excludes committed rows in operator mode.
   - Archive shows only committed rows from current active run/batch session.
   - No commit occurs without explicit manual commit action.

6. **Root-cause hardening (prozessuale Absicherung)**
   - Add a strict “Change-Type Guard” for this area:
     - Heuristik-Änderung: no UX interaction change allowed.
     - UX-Änderung: no commit semantics change allowed.
   - Add explicit commit safety guard in API layer (single manual path, aliases disabled/blocked).
   - Add mandatory pre-merge checklist artifact (`backend/scripts/output/...`) for:
     - Stage expand/action/PDF reachability,
     - Stage/Archive projection contract,
     - commit-path exclusivity.

7. **Release gates + stop rules**
   - Gate G1: Expand row + actions + PDF + form editing must work in 100% of sampled rows.
   - Gate G2: Stage/Archive projections must match contract for active run and empty-session state.
   - Gate G3: Commit requires explicit manual action; no confirm alias may auto-commit.
   - If any gate fails, stop rollout immediately and revert only the offending delta.

## Risk Control
- Keep refactor isolated to Stage page + mail-stage route/service.
- Do not alter unrelated pages/routes/components.
- Add temporary debug counters in run/status panel only if needed for verification, then remove or hide behind diagnostic mode.
- Treat commit semantics as protected surface: changes require dedicated review and explicit operator approval.
