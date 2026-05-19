---
name: Inbox Import Scope+Staging
overview: "Definiert eine harte Scope-Governance (MD + Cursor-Guardrail) und ein umsetzbares Konzept für Inbox-Email-Import: One-Click-Matching-Bestätigung, Batch-Freigabe und zeilenintegrierte Attachment-Ansicht. Enthält zudem eine Best-Practice-Zielstruktur für Rohdatenordner, committed Files und zentrales Dokumentmodell inkl. neuer Dokumenttypen."
todos:
  - id: scope-md-and-guardrails
    content: Erstelle verbindliches Scope-MD und verschärfe AGENT/Rule-Guardrails (Default-Deny, Non-Regression für bestehende Listen).
    status: completed
  - id: staging-ux-design
    content: Definiere UI/Interaction-Design für one-click confirm, selektive Batch-Bestätigung und zeilenlokale Attachment-Expansion.
    status: completed
  - id: api-contract-batch-confirm
    content: Spezifiziere minimalen API-Contract für batch apply/confirm inklusive ready-only Validierung und Teilfehler-Report.
    status: completed
  - id: document-model-and-folders
    content: Definiere finale raw/committed Ordnerkonventionen und Mapping in zentrale Documents-Domain.
    status: completed
  - id: new-document-type-ersthelfer
    content: Plane Einführung Dokumenttyp Ersthelferbescheinigung über Enum-Migration, Seed und OCR/Classification-Allowlist.
    status: completed
  - id: acceptance-and-regression
    content: Definiere Smoke/Regression-Kriterien und Prüfreihenfolge je Paket.
    status: completed
isProject: false
---

# Strikter Scope + Inbox-Import Konzeptplan

## 1) Verbindliche Scope-Grenzen (MD + harte Guardrail)

- **Ziel:** Keine Bereichsüberschreitungen mehr ohne explizite Freigabe.
- **Empfohlene Umsetzung:**
  - Neues Scope-Dokument als verbindliche Team-Regel: `[SCOPE_BOUNDARIES.md](SCOPE_BOUNDARIES.md)`.
  - Ergänzung der Cursor-Guardrail-Regeln in `[AGENTS.md](AGENTS.md)` und `[.cursor/rules/askb-change-scope.mdc](.cursor/rules/askb-change-scope.mdc)` mit:
    - Default-Deny außerhalb expliziter Allow-List.
    - „Vorhandene Listen/Flows nicht anfassen“ als explizite Non-Regression-Regel.
    - Pflicht: jede Aufgabe startet mit Scope-Abschnitt (zulässige Dateien, verbotenen Bereiche).
- **Wichtig:** Keine Drive-by-Änderungen, keine Querverknüpfungen ohne Begründung + Freigabe.

## 2) Architekturentscheidung Dokumentmodell (Empfehlung)

- **Empfehlung (Best Practice für dieses Repo):** Zentrales Dokumentmodell beibehalten (`documents` + `document_types`) statt separater Tabellen pro Dokumentdomäne.
- **Begründung:**
  - Bestehende Flows und FKs sind bereits auf zentrale Dokumente ausgerichtet (`import_items` -> `documents`, Matrix/Requirements).
  - Weniger Kopplung im Code als bei mehreren parallelen Dokument-Domänen.
  - Neue Typen sind kontrolliert erweiterbar (Enum + Seed + OCR-Hints), ohne UI/DB-Schattenmodelle.
- **Erster neuer Typ:** `Ersthelferbescheinigung`.

## 3) Ziel-Ordnerstruktur (Rohdaten vs committed)

- **Rohdaten (staging, unverändert auditierbar):**
  - `datastore/raw/email/<mailbox>/<message-id>/...`
  - `datastore/raw/files/<source>/<import-run-id>/...`
- **Committed (fachlich nutzbar):**
  - `datastore/committed/documents/<owner-kind>/<owner-id-or-slug>/<doc-type>/<yyyy>/<file>`
- **Rechnungsablage (gewünscht):**
  - Eingangsrechnungen Subunternehmer als `doc-type`/Kategorie unter zentralem `documents`.
  - Eingangsrechnungen Lieferanten als eigener `doc-type`/Kategorie unter zentralem `documents`.
- **Konsequenz:** Keine separaten Top-Level-Datenmodelle wie `DocumentsInvoices`/`DocumentsContracts`; stattdessen klare Typisierung + Pfadkonventionen.

## 4) Inbox-Staging UX-Konzept (Klassifizierung)

Zielseite: `[frontend/src/pages/EmailImportWizardPage.jsx](frontend/src/pages/EmailImportWizardPage.jsx)`

- **One-Click Confirm pro Zeile**
  - Neue Primäraktion „Bestätigen“ direkt auf Tabellenzeile (ohne Pflicht zum Aufklappen).
  - Aktion führt definierte Default-Übernahme aus (bei validem prematch + ready state).
- **Batch-Bestätigung**
  - Checkbox pro Zeile + Header-Select-All für gefilterte Treffer.
  - Batch-Aktion „Ausgewählte bestätigen“ statt pauschal „alle sichtbaren“.
  - Option „nur ready + hoher Match-Score“ (Schwellwert) als Safety-Gate.
- **Anhang on-click im jeweiligen Eintrag**
  - Attachments werden im aufgeklappten Detail-`<tr>` derselben Zeile dargestellt.
  - Kein separater globaler Attachment-Block unter der Liste.
  - Viewer bleibt modal möglich, Startpunkt aber zeilenlokal.

## 5) Backend/API-Anpassungen für minimale Kopplung

- Bestehende Endpunkte wiederverwenden, wo möglich: `[frontend/src/lib/api.js](frontend/src/lib/api.js)` (`/mail-stage/items/*`, `commit-batch`, `actions`).
- Falls nötig, kleine Ergänzung statt Umbau:
  - Batch-`applyAction` für selektierte IDs (idempotent, mit Teilfehler-Report).
  - Backend-Validierung „confirm-ready-only“ in `[backend/app/services/email_stage.py](backend/app/services/email_stage.py)`.
- Ziel: UI-Logik schlank halten, Entscheidung/Validierung im Backend zentralisieren.

## 6) Neue Dokumenttypen sauber einführen

- Typ `Ersthelferbescheinigung` über zentralen Typ-Mechanismus einführen in:
  - `[backend/app/models/_base.py](backend/app/models/_base.py)`
  - `[backend/alembic/versions](backend/alembic/versions)` (neue Migration nach Muster bestehender Enum-Migration)
  - `[backend/app/seed/seed.py](backend/app/seed/seed.py)`
  - `[backend/app/services/text_extraction.py](backend/app/services/text_extraction.py)` (Hints/Allowlist)
- Optional: falls als Pflichtnachweis gewünscht, Ergänzung in Requirement/Matrix-Logik in `[backend/app/services/document_import.py](backend/app/services/document_import.py)`.

## 7) Scope-Allow-List für die Umsetzung dieses Pakets

- **Policy/Guardrails:**
  - `[SCOPE_BOUNDARIES.md](SCOPE_BOUNDARIES.md)`
  - `[AGENTS.md](AGENTS.md)`
  - `[.cursor/rules/askb-change-scope.mdc](.cursor/rules/askb-change-scope.mdc)`
- **Inbox-Staging UI/API:**
  - `[frontend/src/pages/EmailImportWizardPage.jsx](frontend/src/pages/EmailImportWizardPage.jsx)`
  - `[frontend/src/lib/api.js](frontend/src/lib/api.js)` (nur falls API-Client erweitert)
  - `[backend/app/services/email_stage.py](backend/app/services/email_stage.py)`
  - `[backend/app/schemas/email_stage.py](backend/app/schemas/email_stage.py)` (nur bei neuen Batch-Contracts)
- **Dokumenttyp-Erweiterung:**
  - `[backend/app/models/_base.py](backend/app/models/_base.py)`
  - `[backend/alembic/versions](backend/alembic/versions)`
  - `[backend/app/seed/seed.py](backend/app/seed/seed.py)`
  - `[backend/app/services/text_extraction.py](backend/app/services/text_extraction.py)`

## 8) Ablauf in 3 PR-geschnittenen Paketen

```mermaid
flowchart TD
  policy[ScopePolicy] --> staging[InboxStagingUX]
  staging --> docTypes[DocumentTypesAndStorage]
  docTypes --> smoke[SmokeAndRegressionChecks]
```

- **Paket A – Scope-Härtung:** nur Policy-Dateien.
- **Paket B – Staging UX:** One-click confirm, batch selected, inline attachments.
- **Paket C – Dokumenttyp + Struktur:** Ersthelferbescheinigung, Pfadkonventionen raw/committed, Import-Mapping.

## 9) Abnahmekriterien

- Aufgaben außerhalb expliziter Allow-List werden nicht umgesetzt.
- Staging: Ein Klick bestätigt einen validen Treffer.
- Batch: Nur selektierte Einträge werden bestätigt, mit Ergebnisreport.
- Attachments klappen in der jeweiligen Zeile auf.
- Neuer Dokumenttyp ist über Migration + Seed + Klassifizierungskette nutzbar.
- Keine Änderungen an Subunternehmer/Dokumente-Seiten außerhalb dieses Scopes.