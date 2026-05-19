---
name: stage1-invoice-gap-fixes
overview: "Readonly Repo- und DB-Check abgeschlossen: zentrale Lücken sind fehlender Attachment-Exclude-Flow, fehlender Buzzword-Katalog, invoice_date nicht als P1, kein post-commit PDF-Merge und Risiken in der finalen Ablage/SharePoint-Idempotenz. Der Plan setzt diese fünf Punkte in kleinen, regressionssicheren Schritten um."
todos:
  - id: exclude-attachments
    content: Persistentes Attachment-Exclude inkl. API/UI-Checkbox und Commit-Filter implementieren.
    status: completed
  - id: buzzword-catalog
    content: DB-basierten Buzzword-/Synonym-Katalog nur für invoice_nr (single coded value) einführen.
    status: completed
  - id: invoice-date-p1
    content: invoice_date als P1 in Policy, Heuristik, Formular und Finalize-Regeln durchziehen.
    status: completed
  - id: post-commit-merge
    content: Post-Commit PDF-Merge (auto + manuell) mit strikten Match-Regeln und Traceability umsetzen.
    status: completed
  - id: storage-sharepoint-hardening
    content: Rechnungsablage und SharePoint-Idempotenz/Kollisionsschutz prüfen und absichern.
    status: completed
  - id: acceptance-gates
    content: Stage-1/Heuristik/Merge/Storage-Abnahme mit reproduzierbaren Smoke- und DB-Gates durchführen.
    status: completed
  - id: no-documents-status-and-list
    content: Status no_documents für Mails ohne Anhang einführen und vollständige Stage-1 Sichtbarkeit (inkl. nicht-Anhang-Mails) durchsetzen.
    status: pending
isProject: false
---

# Stage-1 Invoice Gap Fixes

## Ergebnis des Repo- und DB-Checks

- **Attachment-Exclude fehlt vollständig:** Commit ist item-basiert (`item_ids`) und verarbeitet aktuell alle Stage-Attachments eines Items. Relevante Stellen: [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py), [backend/app/schemas/email_stage.py](/root/askb/backend/app/schemas/email_stage.py), [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx), [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js).
- **Kein Buzzword-/Synonym-Katalog in DB vorhanden:** Es gibt `invoice_learning_memory`, aber keine strukturierte Feld-Synonym-Tabelle. Gemäß Vorgabe wird nur **ein** codierter Value eingeführt: `invoice_nr` (andere Typ-/Wertkontexte kommen aus `document_types`). Migration-Check: [backend/alembic/versions/0036_invoice_policy_contracts_and_learning.py](/root/askb/backend/alembic/versions/0036_invoice_policy_contracts_and_learning.py).
- **`invoice_date` ist nicht P1:** In Policy/Finalize-Logik wird `invoice_date` nicht als required_missing geführt. Relevante Stellen: [backend/app/services/invoice_policy_engine.py](/root/askb/backend/app/services/invoice_policy_engine.py), [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py), [backend/app/services/document_invoices.py](/root/askb/backend/app/services/document_invoices.py).
- **No-attachment-Mails nicht sauber als eigener Klassifizierungsstatus geführt:** Es fehlt ein expliziter Status `no_documents`, der in Stage-1 vollständig sichtbar bleibt.
- **Kein PDF-Binary-Merge vorhanden:** Es gibt nur logisches Grouping in Import-Flow, aber keinen echten Merge für Mail-Stage-Rechnungen. Relevante Stellen: [backend/app/services/document_import.py](/root/askb/backend/app/services/document_import.py), [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py).
- **Ablage/SharePoint teilweise idempotent, aber kollisionsanfällig bei filename-only Checks:** Relevante Stellen: [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py), [backend/alembic/versions/0039_documents_sharepoint_copy_status.py](/root/askb/backend/alembic/versions/0039_documents_sharepoint_copy_status.py), [backend/app/models/document.py](/root/askb/backend/app/models/document.py).

## Umsetzungsannahmen (weil Auswahlfragen übersprungen wurden)

- **Default A:** „Nicht committen“-Anhänge werden **nicht final abgelegt**; bei Commit werden sie aus Stage entfernt, aber mit diagnostischem Event/Reason-Code nachvollziehbar gemacht.
- **Default B:** Auto-Merge nur bei **striktem Business-Key-Match** (Absender + `invoice_nr` + `invoice_date` + Betragskonsistenz), ansonsten manueller Merge.
- **Default C:** `skip already archived` / committed-Checks dürfen funktional ausschließlich aus `documents_emails` abgeleitet werden; keine Stage-/Storage-Schattenquelle.

## Allow-List (expliziter Scope)

- Backend Service/Policy/Storage:
  - [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
  - [backend/app/services/invoice_policy_engine.py](/root/askb/backend/app/services/invoice_policy_engine.py)
  - [backend/app/services/document_invoices.py](/root/askb/backend/app/services/document_invoices.py)
  - [backend/app/services/sharepoint.py](/root/askb/backend/app/services/sharepoint.py)
- Backend API/Schema/Model/Migration:
  - [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py)
  - [backend/app/api/routes/documents.py](/root/askb/backend/app/api/routes/documents.py)
  - [backend/app/schemas/email_stage.py](/root/askb/backend/app/schemas/email_stage.py)
  - [backend/app/models/mail_stage.py](/root/askb/backend/app/models/mail_stage.py)
  - [backend/app/models/document.py](/root/askb/backend/app/models/document.py)
  - [backend/alembic/versions/](/root/askb/backend/alembic/versions/)
- Frontend Wizard/API:
  - [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
  - [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js)
- Rules/Docs:
  - [/.cursor/rules/mailstage-stage1-session-contract.mdc](/root/askb/.cursor/rules/mailstage-stage1-session-contract.mdc)

## Implementierungsplan

### 1) Attachment-Exclude „Checkbox nicht committen“ (Punkt 1)

- DB erweitern um persistentes Attachment-Flag (z. B. `exclude_from_commit` + optional `exclude_reason_code`) in [backend/app/models/mail_stage.py](/root/askb/backend/app/models/mail_stage.py) + Alembic-Migration.
- API ergänzen in [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py): `PATCH /mail-stage/attachments/{id}` für Exclude-Toggle.
- Schema ergänzen in [backend/app/schemas/email_stage.py](/root/askb/backend/app/schemas/email_stage.py): Read/Write-Felder.
- Commit-/Readiness-Pfade filtern in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py):
  - `_validate_confirmable`
  - `_build_takeover_suggestion`
  - `_upsert_documents_email_projection`
  - `_sync_invoice_documents_from_stage_item`
  - `_sync_non_invoice_documents_from_stage_item`
- UI-Checkbox pro Attachment in [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx) + API-Hook in [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js).

### 2) P1-Feldkatalog für `invoice_nr` inkl. Übersetzungen/Synonyme (Punkt 2)

- Neue DB-Tabelle für Feld-Buzzwords/Synonyme (z. B. `document_value_buzzwords`) mit **nur einem** fachlichen `field_key`: `invoice_nr`.
- `document_type`-Kontext wird nicht als eigener Value-Katalog codiert, sondern aus `document_types` bezogen.
- Lesecache + Resolver in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py) und [backend/app/services/document_invoices.py](/root/askb/backend/app/services/document_invoices.py).
- Heuristik-Parser auf Katalog umstellen (statt rein hardcoded Regex), inklusive `faktura numer`, `numer faktury`, `nr faktury`.
- Policy-Weighting für `invoice_nr` explizit als P1 in [backend/app/services/invoice_policy_engine.py](/root/askb/backend/app/services/invoice_policy_engine.py).

### 3) `invoice_date` vollständig als P1 durchziehen (Punkt 3)

- `invoice_date` in P1-Required-Mengen aufnehmen:
  - `POLICY_TRACKED_FIELDS` + `required_missing` in [backend/app/services/invoice_policy_engine.py](/root/askb/backend/app/services/invoice_policy_engine.py)
  - `REQUIRED_FIELDS_BY_DOC_TYPE`/Finalize-Pfade in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
  - Strikte Finalize-Regeln in [backend/app/services/document_invoices.py](/root/askb/backend/app/services/document_invoices.py)
- Klassifizierungs-/Prefill-Formularpfad prüfen und angleichen in [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx), sodass `invoice_date` sichtbar/editierbar und konsistent gespeichert wird.

### 4) Zusammenführen separater PDF-Seiten nur nach Commit (Punkt 4)

- Post-Commit-Merge-Phase in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py):
  - Auto-Merge nur bei striktem Match.
  - Manueller Merge-Endpunkt in [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py) für nicht-eindeutige Fälle.
- Merge-Implementierung als echte PDF-Zusammenführung (nicht nur Gruppierungs-Metadaten) mit eindeutiger Provenance/Trace.
- Merge-Output erst danach als finale Datei markieren; Stage bleibt bereits bereinigt.

### 5) Dateiablagelogik SharePoint + Datastore für Rechnungen absichern (Punkt 5)

- Einheitliche kanonische Ablagepfade und Namenskontrakt in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py) / [backend/app/services/document_invoices.py](/root/askb/backend/app/services/document_invoices.py) prüfen und korrigieren.
- SharePoint-Idempotenz verbessern in [backend/app/services/sharepoint.py](/root/askb/backend/app/services/sharepoint.py) und [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py): nicht nur filename-basierte Kollisionserkennung, sondern Hash-/Metadata-gestützter Abgleich.
- Status-/Retry-Beobachtbarkeit über [backend/app/api/routes/documents.py](/root/askb/backend/app/api/routes/documents.py) vervollständigen.

### 6) Stage-1 Vollständigkeit + `no_documents` Status

- In [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py) neuen Klassifizierungs-/Pipeline-Status `no_documents` für Mails ohne Attachments einführen.
- Listing-Semantik so korrigieren, dass betroffene Mails in Stage-1 sichtbar bleiben (kein stilles Wegfiltern).
- `skipped_already_processed` vollständig aus funktionalen Pfaden entfernen; Altwerte nur lesenormalisieren.
- Sicherstellen, dass der „already archived/committed“-Check ausschließlich `documents_emails` nutzt.
- UI-Darstellung in [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx) für `no_documents` und neue Reason-Codes ergänzen.

## Stop-Gates vor Abschluss

- Stage-1: Excluded Attachments werden nie in finale Rechnungsablage/SharePoint geschrieben.
- Stage-1: Mails ohne Anhang erscheinen mit Status `no_documents` sichtbar in der Liste.
- Heuristik: `invoice_nr` und `invoice_date` sind P1 und erscheinen in `required_missing`, wenn nicht sicher extrahiert.
- Buzzword-Katalog: DB-gestützt, mehrsprachig wirksam (inkl. PL-Begriffe), aber nur für `invoice_nr` als single coded value.
- Merge: Auto nur bei striktem Match, sonst manueller Pfad; Merge passiert nach Commit-Transaktion.
- Storage/SharePoint: keine stillen Kollisionen, nachvollziehbare Retry/Fehlerpfade.
- Commit/Archive-Quelle: `already archived`/`committed` ausschließlich aus `documents_emails`.
- Regression: `npm run smoke:lists`, gezielte Backend-Checks für mail-stage policy/storage/sharepoint, sowie migrationsbezogene DB-Sanity-Checks.
